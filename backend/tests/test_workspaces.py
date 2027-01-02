"""Uploaded data recovery: real SQLite files, not mocked storage."""
import json
import sqlite3
import shutil
import subprocess
from tempfile import TemporaryDirectory
from contextlib import closing
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

KEY = {"X-Workspace-Key": "a"*64}
OTHER = {"X-Workspace-Key": "b"*64}
BASE = "/api/v1/workspaces"


def plan(operation="DELETE"):
    tables=[
        {"name":"Patients (2027)","names":["patient key","name","metadata"],"rows":[
            {"patient key":"0001","name":"Mira","metadata":{"readings":[0,False,None]}},
            {"patient key":"0002","name":"Dev","metadata":{"readings":[1]}},
        ]},
        {"name":"visits","names":["visit","patient key","cost"],"rows":[
            {"visit":1,"patient key":"0001","cost":10.5},
            {"visit":2,"patient key":"0001","cost":20},
            {"visit":3,"patient key":"0002","cost":None},
        ]},
        {"name":"notes","names":["visit","note"],"rows":[
            {"visit":1,"note":"review"},
            {"visit":2,"note":"review"}
        ]},
    ]
    return dict(label="Healthcare import",tables=tables,target=tables[0]["name"],operation=operation,
                filters=[{"name":"patient key","op":"=","value":"0001"}],positions=[0],
                patch={} if operation=="DELETE" else {"patient key":"0099"},
                keys={"Patients (2027)":"patient key","visits":"visit"},
                links=[{"source":"visits","target":"Patients (2027)","columns":["patient key"],"target_columns":["patient key"]},
                       {"source":"notes","target":"visits","columns":["visit"],"target_columns":["visit"]}],
                sql="display only",score=0,linked=0,graph={})


@pytest.fixture
def tmp_path():
    # Keep the SQLite filenames below the Windows path-length ceiling.
    root=Path(__file__).resolve().parents[2] / "artifacts"
    root.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="workspace-test-",dir=root) as folder:
        yield Path(folder)


def client(tmp_path):
    return TestClient(create_app(workspace_dir=tmp_path))


@pytest.mark.parametrize("operation",["DELETE","UPDATE"])
def test_real_database_recovers_exactly(tmp_path,operation):
    with client(tmp_path) as api:
        response=api.post(BASE,headers=KEY,json=plan(operation))
        assert response.status_code==201,response.text
        ident=response.json()["id"]
        url=f"{BASE}/{ident}"
        saved=api.get(url,headers=KEY).json()
        assert saved["meta"]["status"]=="READY"
        assert saved["meta"]["linked"]==4
        assert saved["meta"]["score"]>=70
        assert [c["count"] for c in saved["meta"]["graph"]["counts"]]==[1,2,2]
        assert saved["diff"]["exact"] and saved["diff"]["original"]==7
        assert api.get(url,headers=OTHER).status_code==404
        assert api.get(BASE,headers=OTHER).json()==[]
        assert api.post(url+"/incident",headers=KEY).status_code==200
        incident=api.get(url,headers=KEY).json()
        assert incident["diff"]["missing"]==(operation=="DELETE")
        assert incident["diff"]["changed"]==(operation=="UPDATE")
        assert incident["references"][0]["broken"]==2
        assert api.post(url+"/incident",headers=KEY).status_code==409
        path=next(tmp_path.rglob("*.sqlite3"))
        with closing(sqlite3.connect(path)) as conn, conn:
            assert conn.execute("SELECT COUNT(*) FROM backup_0").fetchone()[0]==2
            assert conn.execute("SELECT COUNT(*) FROM data_0").fetchone()[0]==(1 if operation=="DELETE" else 2)
            if operation=="UPDATE":
                assert json.loads(conn.execute("SELECT c0 FROM data_0 WHERE row_id=0").fetchone()[0])=="0099"
    # Restart a real application against the same persistent workspace root.
    with client(tmp_path) as api:
        assert api.get(url,headers=KEY).json()["meta"]["status"]=="INCIDENT"
        assert api.post(url+"/recover",headers=KEY).status_code==200
        final=api.get(url,headers=KEY).json()
        assert final["meta"]["status"]=="RECOVERED"
        assert final["meta"]["snapshotHash"]==final["meta"]["recoveryHash"]
        assert final["diff"]["exact"]
        assert final["records"]==saved["records"]==final["snapshot"]
        assert final["references"]==saved["references"]
        assert [a["event"] for a in final["meta"]["audit"]]==["SNAPSHOT","INCIDENT","RECOVERY","VERIFIED"]
        assert api.post(url+"/recover",headers=KEY).status_code==409
        assert api.delete(url,headers=KEY).status_code==200
        assert api.get(url,headers=KEY).status_code==404


def test_duplicate_and_unusual_identifiers(tmp_path):
    name='finance"; DROP TABLE metadata; --'
    col="value (INR)"
    rows=[{col:"001.00","status":"open"},{col:"001.00","status":"open"},{col:"5.00","status":"closed"}]
    p=dict(label="Finance export",tables=[dict(name=name,names=[col,"status"],rows=rows)],target=name,
           operation="UPDATE",filters=[dict(name=col,op="=",value="001.00")],positions=[0,1],patch={"status":"reconciled"},
           links=[],keys={})
    with client(tmp_path) as api:
        r=api.post(BASE,headers=KEY,json=p)
        assert r.status_code==201,r.text
        url=f'{BASE}/{r.json()["id"]}'
        assert api.post(url+"/incident",headers=KEY).status_code==200
        assert api.get(url,headers=KEY).json()["diff"]["changed"]==2
        assert api.post(url+"/recover",headers=KEY).status_code==200
        assert [r["value"] for r in api.get(url,headers=KEY).json()["records"]]==rows


@pytest.mark.parametrize("filter_spec,positions", [
    ({"name":"temperature","op":">=","value":25.5},[0,2]),
    ({"name":"temperature","op":"IS","value":None},[3,4]),
    ({"name":"temperature","op":"IS NOT","value":None},[0,1,2]),
    ({"name":"temperature","op":"=","value":"25.5"},[0]),
])
def test_weather_filters(tmp_path,filter_spec,positions):
    rows=[{"temperature":v,"station":"east"} for v in ["25.5","-1",30,None,"  "]]
    p=dict(label="Weather",tables=[dict(name="weather",names=["temperature","station"],rows=rows)],target="weather",
           operation="DELETE",filters=[filter_spec],positions=positions,patch={},links=[],keys={})
    with client(tmp_path) as api:
        r=api.post(BASE,headers=KEY,json=p)
        assert r.status_code==201,r.text
        url=f'{BASE}/{r.json()["id"]}'
        assert api.post(url+"/incident",headers=KEY).status_code==200
        assert api.get(url,headers=KEY).json()["diff"]["missing"]==len(positions)
        assert api.post(url+"/recover",headers=KEY).status_code==200
        assert api.get(url,headers=KEY).json()["diff"]["exact"]


def test_invalid_plans_rejected_without_database(tmp_path):
    with client(tmp_path) as api:
        assert api.post(BASE,json=plan()).status_code==403
        for change in [
            {"positions":[1]}, {"filters":[]}, {"operation":"DROP"}, {"patch":{"name":"x"}},
            {"operation":"UPDATE","patch":{"name":"Mira"}}, {"keys":{"visits":"patient key"}},
            {"links":[dict(source="visits",target="Patients (2027)",columns=["cost"],target_columns=["nameXX"])]},
        ]:
            p=plan()
            p.update(change)
            r=api.post(BASE,headers=KEY,json=p)
            assert r.status_code==422,(change,r.text)
        assert list(tmp_path.rglob("*.sqlite3"))==[]


def test_tampered_snapshot_refuses_recovery(tmp_path):
    with client(tmp_path) as api:
        ident=api.post(BASE,headers=KEY,json=plan()).json()["id"]
        url=f"{BASE}/{ident}"
        assert api.post(url+"/incident",headers=KEY).status_code==200
        with closing(sqlite3.connect(next(tmp_path.rglob("*.sqlite3")))) as conn, conn:
            conn.execute("UPDATE backup_0 SET c1 = ? WHERE row_id=0",(json.dumps("tampered"),))
        r=api.post(url+"/recover",headers=KEY)
        assert r.status_code==409
        assert "integrity" in r.json()["detail"]
        with closing(sqlite3.connect(next(tmp_path.rglob("*.sqlite3")))) as conn, conn:
            assert conn.execute("SELECT COUNT(*) FROM data_0").fetchone()[0]==1


def test_repeat_incident_serialized(tmp_path):
    with client(tmp_path) as api:
        ident=api.post(BASE,headers=KEY,json=plan()).json()["id"]
        url=f"{BASE}/{ident}/incident"
        with ThreadPoolExecutor(2) as pool:
            codes=list(pool.map(lambda _:api.post(url,headers=KEY).status_code,range(2)))
        assert sorted(codes)==[200,409]

def test_actual_frontend_parser_plans_on_server(tmp_path):
    node=shutil.which("node")
    if not node:
        pytest.skip("Node is required for frontend-to-backend contract test.")
    script=Path(__file__).resolve().parents[2]/"frontend"/"tests"/"recovery-plans.mjs"
    plans=json.loads(subprocess.check_output([node,str(script)],encoding="utf-8"))
    assert len(plans)==3
    with client(tmp_path) as api:
        for p in plans:
            r=api.post(BASE,headers=KEY,json=p)
            assert r.status_code==201,(p["label"],r.text)
            url=f'{BASE}/{r.json()["id"]}'
            ready=api.get(url,headers=KEY).json()
            assert ready["meta"]["score"]==p["score"]
            assert ready["meta"]["linked"]==p["linked"]
            assert api.post(url+"/incident",headers=KEY).status_code==200
            assert api.post(url+"/recover",headers=KEY).status_code==200
            assert api.get(url,headers=KEY).json()["records"]==ready["snapshot"]
