"""Persistent, isolated database recovery for user-provided structured data.

User identifiers are metadata only. SQL identifiers are generated internally and
all values are bound. The workspace never connects to the original data source.
"""
from collections import defaultdict, deque
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import math
import re
import sqlite3
from uuid import uuid4
from threading import Lock

from fastapi import APIRouter, Header, HTTPException, Request
from starlette.concurrency import run_in_threadpool

MAX_BYTES = 48 * 1024 * 1024
MAX_RUNS = 20
CREATE_LOCK = Lock()
KEY = re.compile(r"[0-9a-f]{64}")
ID = re.compile(r"[0-9a-f]{32}")


def require(condition, message, status=422):
    if not condition:
        raise HTTPException(status, message)


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def stamp(event, message):
    return dict(event=event, message=message, at=datetime.now(timezone.utc).isoformat())


def blank(value):
    return value is None or isinstance(value, str) and not value.strip()


def token(value):
    if value is True:
        return "true"
    if value is False:
        return "false"
    if type(value) in (int, float):
        if value == 0:
            return "0"
        number = float(value)
        # Match JS stringification for integral numbers and exponent notation.
        s = repr(number)
        if 1e-6 <= abs(number) < 1e21:
            from decimal import Decimal
            return format(Decimal(s), "f").rstrip("0").rstrip(".") if "." in format(Decimal(s), "f") else format(Decimal(s), "f")
        return re.sub(r"e([+-])0+(\d+)", r"e\1\2", s.replace(".0e", "e"))
    return str(value)


def scalar(value):
    return value is None or type(value) in (str, bool, int, float)


def valid_value(value, depth=0):
    require(depth <= 32, "Nested data exceeds 32 levels.")
    if type(value) in (int, float):
        require((type(value) is int and abs(value) <= 9007199254740991) or (type(value) is float and math.isfinite(value) and (not value.is_integer() or abs(value) <= 9007199254740991)),
                "Numbers must be finite and exactly representable; import large identifiers as text.")
    elif isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise HTTPException(422, "Invalid Unicode text in dataset.") from None
    elif isinstance(value, list):
        for element in value:
            valid_value(element, depth+1)
    elif isinstance(value, dict):
        for key, element in value.items():
            valid_value(key, depth+1)
            valid_value(element, depth+1)
    else:
        require(scalar(value), "Unsupported cell value.")


def match(row, f):
    v, op, expected = row[f["name"]], f["op"], f["value"]
    if op == "IS":
        return blank(v)
    if op == "IS NOT":
        return not blank(v)
    if blank(v):
        return False
    if type(expected) in (int, float):
        try:
            actual = float(v)
        except (ValueError, TypeError, OverflowError):
            actual = float("nan")
    else:
        actual = token(v)
        # JS compares text using UTF-16 code units.
        if op not in ("=", "!=", "<>"):
            actual, expected = actual.encode("utf-16-be", "surrogatepass"), expected.encode("utf-16-be", "surrogatepass")
    return {"=": lambda: actual == expected, "!=": lambda: actual != expected,
            "<>": lambda: actual != expected, "<": lambda: actual < expected,
            ">": lambda: actual > expected, "<=": lambda: actual <= expected,
            ">=": lambda: actual >= expected}[op]()


def reject_constant(value):
    raise ValueError("Non-finite numeric value")


def valid_name(value):
    return isinstance(value, str) and 0 < len(value) <= 512


def validate(plan):
    require(isinstance(plan, dict), "Expected a recovery plan.")
    tables = plan.get("tables")
    require(isinstance(tables, list) and 1 <= len(tables) <= 16, "Import 1–16 tables.")
    data, names, rows_count, cells = {}, {}, 0, 0
    for table in tables:
        require(isinstance(table, dict), "Invalid table.")
        name, cols, rows = table.get("name"), table.get("names"), table.get("rows")
        require(valid_name(name) and name not in names, "Invalid or duplicate table name.")
        require(isinstance(cols, list) and 1 <= len(cols) <= 250 and all(map(valid_name, cols)) and len(set(cols)) == len(cols), "Invalid or duplicate columns.")
        require(isinstance(rows, list) and rows, "Each table must have records.")
        rows_count += len(rows)
        cells += len(rows)*len(cols)
        require(rows_count <= 100000 and cells <= 600000, "Dataset exceeds 100,000 records or 600,000 cells.")
        columns = set(cols)
        for row in rows:
            require(isinstance(row, dict) and set(row) == columns, "Every row must match its table columns.")
            valid_value(row)
        data[name], names[name] = rows, cols
    target, op = plan.get("target"), plan.get("operation")
    require(isinstance(target, str) and target in data and op in ("DELETE", "UPDATE"), "Select a valid table and operation.")
    filters, patch = plan.get("filters"), plan.get("patch")
    require(isinstance(filters, list) and 1 <= len(filters) <= 250, "A matching condition is required.")
    for f in filters:
        require(isinstance(f, dict) and isinstance(f.get("name"), str) and f["name"] in names[target]
                and f.get("op") in ("IS", "IS NOT", "=", "!=", "<>", "<", ">", "<=", ">=")
                and "value" in f and (type(f["value"]) in (str, int, float) or f["value"] is None),
                "Invalid condition.")
        require((f["value"] is None) == (f["op"] in ("IS", "IS NOT")), "Use IS NULL for missing cells.")
        valid_value(f["value"])
        require(all(scalar(r[f["name"]]) for r in data[target]), "Nested fields cannot be used as conditions.")
    require(isinstance(patch, dict) and ((op == "UPDATE" and bool(patch)) or (op == "DELETE" and not patch))
            and all(k in names[target] and (type(v) in (str, int, float) or v is None) for k,v in patch.items()), "Invalid update.")
    for k, v in patch.items():
        valid_value(v)
        require(all(scalar(r[k]) for r in data[target]), "Nested fields cannot be directly updated.")
    positions = [i for i, row in enumerate(data[target]) if all(match(row, f) for f in filters)]
    supplied = plan.get("positions")
    require(positions and isinstance(supplied, list) and all(type(i) is int for i in supplied)
            and positions == supplied, "The server's matching records differ from the preview. Check your filter.")
    require(op == "DELETE" or any(canonical(data[target][i]) != canonical({**data[target][i], **patch}) for i in positions),
            "The requested update changes no stored values.")
    links = plan.get("links")
    require(isinstance(links, list) and len(links) <= 64, "Confirm at most 64 relationships.")
    clean = []
    seen = set()
    for e in links:
        require(isinstance(e, dict) and isinstance(e.get("source"), str) and isinstance(e.get("target"), str)
                and e["source"] in data and e["target"] in data, "Invalid relationship tables.")
        s,t = e["source"],e["target"]
        a,b = e.get("columns"),e.get("target_columns")
        require(isinstance(a,list) and isinstance(b,list) and len(a)==len(b)==1 and a[0] in names[s] and b[0] in names[t], "Relationships require existing single columns.")
        identity = (s,t,a[0],b[0])
        require(identity not in seen, "Duplicate relationship.")
        seen.add(identity)
        parents = [r[b[0]] for r in data[t]]
        require(all(scalar(v) and not blank(v) for v in parents) and len({token(v) for v in parents})==len(parents),
                "Confirmed parent keys must be unique and complete.")
        require(all(scalar(r[a[0]]) for r in data[s]), "Relationship keys must be scalar.")
        clean.append(dict(source=s,target=t,columns=a,target_columns=b))
    keymap = plan.get("keys", {})
    require(isinstance(keymap, dict), "Invalid key map.")
    keys = {}
    for t, cols in names.items():
        k = keymap.get(t)
        if k is not None:
            require(isinstance(k,str) and k in cols, "Invalid key column.")
            values = [r[k] for r in data[t]]
            require(all(scalar(v) and not blank(v) for v in values) and len({token(v) for v in values}) == len(values),
                    "Confirmed keys must be unique and complete.")
            keys[t] = k
    label = plan.get("label", "Imported dataset")
    require(isinstance(label,str) and 0 < len(label) <= 512, "Invalid workspace name.")
    # Rebuild all impact evidence on server, never trust preview statistics.
    scope = [target]
    for t in scope:
        for e in clean:
            if e["target"] == t and e["source"] not in scope:
                scope.append(e["source"])
    indexes = []
    for e in clean:
        index = defaultdict(list)
        for i,r in enumerate(data[e["source"]]):
            v=r[e["columns"][0]]
            if not blank(v):
                index[token(v)].append(i)
        indexes.append((e,index))
    hit = defaultdict(set)
    hit[target].update(positions)
    queue = deque((target,i) for i in positions)
    while queue:
        t,i = queue.popleft()
        for e,index in indexes:
            if e["target"] != t:
                continue
            value=data[t][i][e["target_columns"][0]]
            if blank(value):
                continue
            s=e["source"]
            for j in index.get(token(value),[]):
                if j not in hit[s]:
                    hit[s].add(j)
                    queue.append((s,j))
    linked = sum(map(len,hit.values()))-len(positions)
    counts = [dict(name=t,count=len(positions) if t==target else len(hit[t]),
                   direct=any(e["target"]==target and e["source"]==t for e in clean)) for t in scope]
    selected=set(positions)
    after={**data,target:[r if i not in selected else {**r,**patch} for i,r in enumerate(data[target]) if op!="DELETE" or i not in selected]}
    initial = reference_checks(data, clean)
    predicted = reference_checks(after, clean)
    blockers = []
    keycols = {e["target_columns"][0] for e in clean if e["target"]==target}
    if target in keys:
        keycols.add(keys[target])
    for k in sorted(keycols):
        values=[r[k] for r in after[target]]
        if any(blank(v) for v in values) or len({token(v) for v in values})!=len(values):
            blockers.append(f"{target}.{k}: missing or duplicate key after the change.")
    for old,new in zip(initial,predicted):
        if new["broken"] and target in (new["source"],new["target"]):
            blockers.append(f'{new["source"]}.{new["from"]}: {new["broken"]} unmatched references after the change ({old["broken"]} before).')
    edit_key = any(k in keycols or any(e["source"]==target and k in e["columns"] for e in clean) for k in patch)
    score = min(100, (25 if op=="DELETE" else 10) + (0 if target in keys and any(f["name"]==keys[target] and f["op"]=="=" for f in filters) else 10)
                + (20 if edit_key else 0) + min(15,(len(positions)-1)*5) + min(15,linked*3) + (40 if blockers else 0))
    return dict(label=label,tables=[dict(name=t,names=names[t],count=len(data[t])) for t in data],
                target=target,operation=op,positions=positions,patch=patch,filters=filters,keys=keys,
                sql=str(plan.get("sql",""))[:4096],risk="High" if score>=70 else "Medium" if score>=35 else "Low",
                score=score,linked=linked,blockers=blockers,links=clean,graph=dict(counts=counts,edges=[e for e in clean if e["source"] in scope and e["target"] in scope]),
                original=rows_count,initialReferences=initial), data


def reference_checks(data, links):
    result=[]
    for e in links:
        s,t,a,b=e["source"],e["target"],e["columns"][0],e["target_columns"][0]
        parents={token(r[b]) for r in data[t] if not blank(r[b])}
        children=[token(r[a]) for r in data[s] if not blank(r[a])]
        broken=sum(v not in parents for v in children)
        result.append(dict(source=s,target=t,**{"from":a,"to":b},matched=len(children)-broken,broken=broken))
    return result


@contextmanager
def database(path, write=False, create=False):
    require(create or path.is_file(), "Workspace not found.", 404)
    conn=sqlite3.connect(path, timeout=20)
    try:
        conn.execute("PRAGMA busy_timeout=20000")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def metadata(conn):
    return json.loads(conn.execute("SELECT value FROM metadata WHERE id=1").fetchone()[0])


def save_meta(conn, meta):
    conn.execute("INSERT OR REPLACE INTO metadata VALUES(1,?)",(canonical(meta),))


def read_records(conn, meta, prefix):
    records=[]
    for i,t in enumerate(meta["tables"]):
        for row in conn.execute(f"SELECT * FROM {prefix}_{i} ORDER BY row_id"):
            records.append(dict(run=meta["id"],table=t["name"],index=row[0],value=dict(zip(t["names"],map(json.loads,row[1:])))))
    return records


def digest(records):
    return sha256(canonical(records).encode()).hexdigest()


def by_id(records):
    return {(r["table"],r["index"]):r for r in records}


def difference(current, snapshot):
    a,b=by_id(current),by_id(snapshot)
    missing=len(b.keys()-a.keys())
    added=len(a.keys()-b.keys())
    changed=sum(canonical(a[k]["value"])!=canonical(b[k]["value"]) for k in a.keys()&b.keys())
    return dict(missing=missing,added=added,changed=changed,exact=not(missing+added+changed),current=len(a),original=len(b))


def refs(records,meta):
    data={t["name"]:[] for t in meta["tables"]}
    for r in records:
        data[r["table"]].append(r["value"])
    return reference_checks(data,meta["links"])


def verified_snapshot(conn,meta):
    snapshot=read_records(conn,meta,"backup")
    require(digest(snapshot)==meta["snapshotHash"], "Snapshot integrity check failed. No database writes committed.",409)
    return snapshot


def create(owner, plan):
    meta,data=validate(plan)
    with CREATE_LOCK:
        return persist(owner, meta, data)


def persist(owner, meta, data):
    owner.mkdir(parents=True, exist_ok=True)
    require(len(list(owner.glob("*.sqlite3")))<MAX_RUNS,"Remove an old workspace before creating a new one.",409)
    ident=uuid4().hex
    path=owner/f"{ident}.pending"
    final=owner/f"{ident}.sqlite3"
    meta.update(id=ident,storage="SQLite",status="READY",created=datetime.now(timezone.utc).isoformat(),
                audit=[stamp("SNAPSHOT","SQLite database tables and independent recovery snapshot committed.")])
    try:
        with database(path,write=True,create=True) as conn:
            conn.execute("CREATE TABLE metadata(id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
            for i,t in enumerate(meta["tables"]):
                columns=",".join(f"c{j} TEXT NOT NULL" for j in range(len(t["names"])))
                markers=",".join("?" for _ in range(len(t["names"])+1))
                for prefix in ("data","backup"):
                    conn.execute(f"CREATE TABLE {prefix}_{i}(row_id INTEGER PRIMARY KEY,{columns})")
                    conn.executemany(f"INSERT INTO {prefix}_{i} VALUES({markers})",
                        ((j, *[canonical(r[k]) for k in t["names"]]) for j,r in enumerate(data[t["name"]])))
            meta["snapshotHash"]=digest(read_records(conn,meta,"backup"))
            require(difference(read_records(conn,meta,"data"),read_records(conn,meta,"backup"))["exact"],
                    "Snapshot verification failed.",500)
            save_meta(conn,meta)
        path.replace(final)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return {"id":ident}


def read(path):
    with database(path) as conn:
        meta=metadata(conn)
        snapshot=verified_snapshot(conn,meta)
        records=read_records(conn,meta,"data")
        return dict(meta=meta,records=records,snapshot=snapshot,diff=difference(records,snapshot),references=refs(records,meta))


def mutate(path, recover=False):
    with database(path,write=True) as conn:
        meta=metadata(conn)
        require(meta["status"]==("INCIDENT" if recover else "READY"),"Workspace state changed. Refresh and try again.",409)
        snapshot=verified_snapshot(conn,meta)
        current=read_records(conn,meta,"data")
        before=difference(current,snapshot)
        if recover:
            require(before==meta["incident"] and not before["added"],"Database changed after the recorded incident. Recovery paused.",409)
            # Verify the exact incident footprint, not just its counts.
            require(digest(current)==meta["incidentHash"],"Database changed after the incident. Recovery paused.",409)
            found=by_id(current)
            table_index={t["name"]:i for i,t in enumerate(meta["tables"])}
            for r in snapshot:
                k=(r["table"],r["index"])
                if k not in found or canonical(found[k]["value"])!=canonical(r["value"]):
                    i=table_index[r["table"]]
                    cols=meta["tables"][i]["names"]
                    marks=",".join("?" for _ in range(len(cols)+1))
                    conn.execute(f"INSERT OR REPLACE INTO data_{i} VALUES({marks})",(r["index"],*[canonical(r["value"][c]) for c in cols]))
            actual=read_records(conn,meta,"data")
            verification=difference(actual,snapshot)
            require(verification["exact"] and digest(actual)==meta["snapshotHash"],"Recovery verification failed; rolled back.",409)
            meta.update(status="RECOVERED",verification=verification,recoveryHash=digest(actual))
            meta["audit"] += [stamp("RECOVERY",f'{before["missing"]} missing records restored; {before["changed"]} modified records reverted.'),
                              stamp("VERIFIED",f'All {verification["original"]} records and values match the SHA-256 snapshot.')]
        else:
            require(before["exact"],"Current database differs from snapshot. No incident applied.",409)
            i=next(i for i,t in enumerate(meta["tables"]) if t["name"]==meta["target"])
            cols=meta["tables"][i]["names"]
            if meta["operation"]=="DELETE":
                conn.executemany(f"DELETE FROM data_{i} WHERE row_id=?",((p,) for p in meta["positions"]))
            else:
                patch=meta["patch"]
                assignments=",".join(f"c{cols.index(k)}=?" for k in patch)
                bind=[canonical(v) for v in patch.values()]
                conn.executemany(f"UPDATE data_{i} SET {assignments} WHERE row_id=?",([*bind,p] for p in meta["positions"]))
            actual=read_records(conn,meta,"data")
            observed=difference(actual,snapshot)
            require(not observed["exact"] and not observed["added"] and
                    (observed["missing"]==len(meta["positions"]) and not observed["changed"] if meta["operation"]=="DELETE" else not observed["missing"]),
                    "Unexpected incident outcome; rolled back.",409)
            meta.update(status="INCIDENT",incident=observed,incidentHash=digest(actual),incidentReferences=refs(actual,meta))
            meta["audit"].append(stamp("INCIDENT",f'{len(meta["positions"])} matching records processed; {observed["missing"]} missing and {observed["changed"]} modified.'))
        save_meta(conn,meta)
    return {"status":meta["status"]}


def router(root: Path):
    api=APIRouter(prefix="/api/v1/workspaces",tags=["Uploaded dataset recovery"])
    def owner(key):
        require(isinstance(key,str) and KEY.fullmatch(key), "Workspace access key required.",403)
        return root/sha256(key.encode()).hexdigest()
    def path(key,ident):
        require(ID.fullmatch(ident),"Workspace not found.",404)
        return owner(key)/f"{ident}.sqlite3"

    @api.post("",status_code=201)
    async def new(request:Request,x_workspace_key:str|None=Header(None)):
        folder=owner(x_workspace_key)
        body=bytearray()
        async for chunk in request.stream():
            require(len(body)+len(chunk)<=MAX_BYTES,"Parsed dataset exceeds 48 MB.",413)
            body.extend(chunk)
        try:
            plan=json.loads(body,parse_constant=reject_constant)
        except (ValueError,RecursionError):
            raise HTTPException(422,"Invalid JSON recovery plan.") from None
        return await run_in_threadpool(create,folder,plan)

    @api.get("")
    def listing(x_workspace_key:str|None=Header(None)):
        results=[]
        for file in owner(x_workspace_key).glob("*.sqlite3"):
            with database(file) as conn:
                results.append(metadata(conn))
        return sorted(results,key=lambda r:r["created"],reverse=True)

    @api.get("/{ident}")
    def detail(ident:str,x_workspace_key:str|None=Header(None)):
        return read(path(x_workspace_key,ident))

    @api.post("/{ident}/incident")
    def incident(ident:str,x_workspace_key:str|None=Header(None)):
        return mutate(path(x_workspace_key,ident))

    @api.post("/{ident}/recover")
    def recovery(ident:str,x_workspace_key:str|None=Header(None)):
        return mutate(path(x_workspace_key,ident),True)

    @api.delete("/{ident}")
    def remove(ident:str,x_workspace_key:str|None=Header(None)):
        file=path(x_workspace_key,ident)
        require(file.is_file(),"Workspace not found.",404)
        try:
            file.unlink()
        except PermissionError:
            raise HTTPException(409,"Workspace is busy. Retry after the operation completes.") from None
        return {"removed":True}
    return api
