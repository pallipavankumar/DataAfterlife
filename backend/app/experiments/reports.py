"""Versioned experiment reports, atomic JSON and CSV exports."""
from pathlib import Path
from datetime import datetime, timezone
from uuid import UUID
import csv
from html import escape
import json
import os
from app.config import ROOT
from app.experiments.metrics import report_summary

RESULTS_DIR=ROOT/"artifacts"/"experiments"
REPORT_SCHEMA="dataafterlife-benchmark-v1"

def now_iso():
    return datetime.now(timezone.utc).isoformat()

def _safe_id(run_id):
    return str(UUID(str(run_id)))

def atomic_json(path, data):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(data,indent=2,allow_nan=False),encoding="utf-8")
    os.replace(temp,path)

def build_report(manifest, rows, batches, status):
    return {"schema":REPORT_SCHEMA,"source":"MEASURED_ISOLATED_POSTGRESQL","status":status,
            "updated_at":now_iso(),"manifest":manifest,
            "completed_batches":len(batches),"expected_batches":manifest["repeats"]*len(manifest["strategies"]),
            "rows":rows,"batch_observations":batches,**report_summary(rows,manifest["strategies"],manifest["scenarios"])}

def csv_file(path, rows):
    if not rows:
        return
    keys=list(dict.fromkeys(k for row in rows for k in row))
    tmp=path.with_suffix(".tmp")
    with tmp.open("w",encoding="utf-8-sig",newline="") as file:
        writer=csv.DictWriter(file,fieldnames=keys)
        writer.writeheader()
        writer.writerows({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in row.items()} for row in rows)
    os.replace(tmp,path)

def render_plots(report):
    """Dependency-free, printable plots from measured rows only."""
    manifest=report["manifest"]
    def rate(value):
        return "Not measured" if value is None else f"{100*value:.1f}%"
    def bars(row):
        n=row["n"]
        label=escape(row["label"])
        if n:
            widths=[100*row[k]/n for k in ("completed","compensated","unresolved")]
            segments="".join(f'<span class="{k}" style="width:{w:.6f}%"></span>' for k,w in zip(("complete","comp","unresolved"),widths))
        else:
            segments=""
        return f'<div class="row"><b>{label}</b><div class="track">{segments}</div><div>{rate(row["success_rate"])} · {row["verified"]}/{n}</div></div>'
    rows=report["strategies"]
    maximum=max([r["recovery"]["p95_ms"] or 0 for r in rows]+[1])
    latency="".join(f'<div class="row"><b>{escape(r["label"])}</b><div class="track"><span class="time" style="width:{100*(r["recovery"]["p95_ms"] or 0)/maximum:.6f}%"></span></div><div>{str(round(r["recovery"]["p95_ms"],1))+" ms" if r["recovery"]["p95_ms"] is not None else "Not measured"} · n={r["recovery"]["n"]}</div></div>' for r in rows)
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>DataAfterlife research plots</title>
<style>body{{font-family:system-ui,sans-serif;margin:40px auto;padding:0 20px;max-width:1000px;color:#142738;background:#fff}}h1{{font-size:30px}}h2{{margin-top:32px}}p{{line-height:1.6;color:#526575}}.row{{display:grid;grid-template-columns:190px minmax(100px,1fr) 160px;gap:12px;align-items:center;margin:12px 0;font-size:13px}}.track{{display:flex;height:22px;background:#edf1f4;border-radius:3px;overflow:hidden;print-color-adjust:exact;-webkit-print-color-adjust:exact}}.complete{{background:#118776}}.comp{{background:#3786c7}}.unresolved{{background:#bf765a}}.time{{background:#5476a0}}.legend{{display:flex;gap:20px;flex-wrap:wrap;font-size:13px}}.legend i{{display:inline-block;width:10px;height:10px;margin-right:5px;print-color-adjust:exact;-webkit-print-color-adjust:exact}}@media(max-width:650px){{.row{{grid-template-columns:1fr}}}}</style>
<h1>DataAfterlife — measured recovery experiments</h1><p>Isolated PostgreSQL · Seed {manifest["seed"]} · {manifest["repeats"]} planned repeats · {escape(report["status"])} · {report["completed_batches"]}/{report["expected_batches"]} measured batches.</p>
<h2>Verified outcomes among affected cases</h2><div class="legend"><span><i class="complete"></i>Completed</span><span><i class="comp"></i>Compensated</span><span><i class="unresolved"></i>Unresolved</span></div>
{"".join(bars(r) for r in rows)}
<h2>Recovery duration, p95</h2><p>Verified affected cases only; unknown or unresolved durations excluded. Scale from 0 to {maximum:.1f} ms.</p>{latency}
<p>Workload SHA-256: {escape(manifest.get("workload_hash","Unavailable"))}. Synthetic local workload; results do not establish production performance. Partial and pilot reports require cautious interpretation. Refer to report.json for per-scenario sample sizes, uncertainty, matched comparisons, and raw evidence.</p></html>"""

def write_report(report, root=RESULTS_DIR):
    directory=root/_safe_id(report["manifest"]["experiment_id"])
    directory.mkdir(parents=True,exist_ok=True)
    csv_file(directory/"cases.csv",report["rows"])
    csv_file(directory/"strategies.csv",report["strategies"])
    csv_file(directory/"scenarios.csv",report["scenarios"])
    csv_file(directory/"paired.csv",report["paired"])
    if report["rows"]:
        plot_tmp=directory/"plots.tmp"
        plot_tmp.write_text(render_plots(report),encoding="utf-8")
        os.replace(plot_tmp,directory/"plots.html")
    atomic_json(directory/"report.json",report)
    return directory

def read_report(run_id, root=RESULTS_DIR):
    try:
        path=root/_safe_id(run_id)/"report.json"
        obj=json.loads(path.read_text(encoding="utf-8"))
        if obj.get("schema")!=REPORT_SCHEMA or obj.get("source")!="MEASURED_ISOLATED_POSTGRESQL" or obj["manifest"]["experiment_id"]!=_safe_id(run_id) or not all(k in obj for k in ("rows","status","updated_at","completed_batches","expected_batches","strategies","scenarios","paired")) or not all(k in obj["manifest"] for k in ("seed","repeats")):
            raise ValueError("Invalid experiment report")
        return obj
    except (OSError,ValueError,KeyError,TypeError):
        return None

def list_reports(root=RESULTS_DIR):
    if not root.is_dir():
        return []
    items=[]
    for child in root.iterdir():
        if not child.is_dir():
            continue
        report=read_report(child.name,root)
        if report:
            items.append({"experiment_id":report["manifest"]["experiment_id"],"seed":report["manifest"]["seed"],
                          "repeats":report["manifest"]["repeats"],"status":report["status"],"updated_at":report["updated_at"],
                          "completed_batches":report["completed_batches"],"expected_batches":report["expected_batches"],
                          "measured_cases":len(report["rows"])})
    return sorted(items,key=lambda r:r["updated_at"],reverse=True)[:30]
