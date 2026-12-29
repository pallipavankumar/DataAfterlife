"""Generate a printable project report from validated saved evidence, never live writes."""
from html import escape
from pathlib import Path
import json
from app.config import ROOT
from app.release import release_evidence


def e(v):
    return escape(str(v)) if v is not None else "Not measured"


def pct(v):
    return "Not measured" if v is None else f"{100*v:.1f}%"


def number(v, digits=2):
    return "Not measured" if v is None else f"{v:,.{digits}f}"


def cell_row(items):
    return "<tr>" + "".join("<td>" + e(i) + "</td>" for i in items) + "</tr>"


def render(data):
    b = data["benchmark"]
    model = data["model"]
    d = data["dataset"]
    stats = ""
    if b:
        rows = b["strategy_metrics"]
        table = "".join(cell_row([r["label"], f'{r["verified"]}/{r["n"]} ({pct(r["success_rate"])})',
                                  r["completed"], r["compensated"], r["unresolved"],
                                  number(r["recovery"]["median_ms"], 1), number(r["mean_cost"], 3)]) for r in rows)
        bars = []
        for r in rows:
            segments = "".join(f'<i class="{k}" style="width:{(100*r[v]/r["n"] if r["n"] else 0):.4f}%"></i>'
                               for k, v in (("done", "completed"), ("comp", "compensated"), ("unresolved", "unresolved")))
            bars.append(f'<div class="barrow"><b>{e(r["label"])}</b><div class="track">{segments}</div><b>{e(r["verified"])}/{e(r["n"])}</b></div>')
        paired = "".join(cell_row([r["comparator"], r["paired_n"], r["proposed_only"], r["comparator_only"],
                                    number(r["delta_percentage_points"], 1), r["both_verified_n"],
                                    number(r["median_recovery_delta_ms"], 1)]) for r in b["paired"])
        config = "Full study configuration" if b["research_configuration"] else "Pilot only"
        stats = f'''<p class="kicker">{e(config)} | Seed {e(b["seed"])} | {e(b["repeats"])} repeat(s) | {e(b["scenario_count"])} fault scenarios | {e(b["strategy_count"])} strategies</p>
<div class="cards"><div><small>Affected cases</small><strong>{b["affected"]}</strong><small>Across measured strategies</small></div><div><small>Proposed verified</small><strong>{b["proposed_verified"]}/{b["proposed_n"]}</strong><small>Actual terminal checks</small></div><div><small>Healthy control verification</small><strong>{b["healthy_verified"]}/{b["healthy"]}</strong></div><div><small>Observed extra effects</small><strong>{b["duplicate_effects"] if b["duplicate_observed"] == b["measured_cases"] else "Partial"}</strong><small>{b["duplicate_observed"]}/{b["measured_cases"]} measured</small></div></div>
<p>Measured in {e(b["completed_batches"])} completed isolated PostgreSQL batches. Faults observed: {b["fault_observed"]}/{b["affected"]}. Model-scored windows: {b["model_windows"]}; advisory warnings: {b["warnings"]}. These are existing saved observations, not a new run by this export.</p>
<div class="legend"><span><i class="done"></i>Completed</span><span><i class="comp"></i>Compensated</span><span><i class="unresolved"></i>Unresolved</span></div>
{"".join(bars)}
<div class="scroll"><table><thead><tr><th>Strategy</th><th>Verified</th><th>Completed</th><th>Compensated</th><th>Unresolved</th><th>Median recovery (ms)</th><th>Mean cost proxy</th></tr></thead><tbody>{table}</tbody></table></div>
<p class="note">Recovery duration includes only verified affected cases. Compare sample sizes; the cost proxy combines cancellation/unverified status, refund fraction and inventory hold, not real currency losses. The report does not automatically infer significance or superiority.</p>
<h3>Paired comparison: proposed minus comparator</h3><div class="scroll"><table><thead><tr><th>Comparator</th><th>Matching cases</th><th>Proposed only verified</th><th>Comparator only verified</th><th>Resolution delta (pp)</th><th>Both verified n</th><th>Median recovery delta (ms)</th></tr></thead><tbody>{paired}</tbody></table></div><p>Positive resolution delta favors the proposed method; negative duration delta means faster for the matched verified subset. Unavailable measurements are never treated as zero.</p>
<div class="source"><b>Source:</b> artifacts/experiments/{e(b["experiment_id"])}/report.json and associated CSV exports.<br><b>Workload SHA-256:</b> {e(b["workload_hash"])}<br><b>Source SHA-256 at run time:</b> {e(b["source_hash"])}<br><b>Finished at (UTC):</b> {e(b["finished_at"])}</div>'''
    else:
        stats = '<div class="warning">No completed consistent three-strategy benchmark export found. Run the experiment before reporting any results.</div>'
    model_html = '<p>Validated synthetic model artifacts unavailable.</p>'
    if model and d:
        held = model["heldout"]
        rows = "".join(cell_row([name, r["windows"], pct(r["precision"]), pct(r["recall"]), pct(r["f1"]),
                                  number(r["pr_auc_average_precision"], 3), number(r["false_alerts_per_100_windows"], 1)])
                       for name, r in (("Random forest", held["random_forest"]), ("Error-rate threshold", held["error_rate_threshold"])))
        dataset_rows = "".join(cell_row([name, count]) for name, count in d["row_counts"].items())
        model_html = f'''<p>Seeded simulator generated {e(d["runs"])} runs, with 60-second feature windows and a {e(model["horizon_s"])}-second forecast horizon. Chronological group splitting prevents same-run leakage (training, validation and held-out runs are disjoint). The dataset manifest and model checksum were checked.</p>
<div class="scroll"><table><thead><tr><th>Dataset file</th><th>Rows</th></tr></thead><tbody>{dataset_rows}</tbody></table></div>
<div class="scroll"><table><thead><tr><th>Method</th><th>Test windows</th><th>Precision</th><th>Recall</th><th>F1</th><th>Avg precision</th><th>False alerts / 100</th></tr></thead><tbody>{rows}</tbody></table></div>
<p>Interpret recall alongside precision, F1 and false alerts. Probability is not calibrated. These metrics come from a held-out synthetic dataset, not measured production forecasting or the recovery benchmark. Insufficient runtime telemetry invokes fallback.</p><div class="source"><b>Source:</b> artifacts/ml/manifest.json; datasets/generated/manifest.json<br><b>Model:</b> {e(model["model_version"])} | <b>Dataset SHA-256:</b> {e(d["dataset_hash"])}</div>'''
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DataAfterlife Project Report</title><style>
:root{{--ink:#17313d;--muted:#546b76;--teal:#007f72;--line:#cddce1}}*{{box-sizing:border-box}}body{{margin:0;background:#edf4f4;color:var(--ink);font:15px/1.65 system-ui,Segoe UI,sans-serif}}main{{max-width:1120px;margin:30px auto;padding:36px;background:#fff;border:1px solid var(--line);border-radius:15px}}header{{padding:32px 36px;background:linear-gradient(125deg,#183c49,#11685f);color:white;border-radius:12px}}header h1{{font-size:clamp(30px,5vw,54px);line-height:1.05;letter-spacing:-1.6px;margin:12px 0}}header p{{max-width:850px;color:#e1f2ef}}header .kicker{{color:#b9f0df}}.kicker{{font-size:13px;font-weight:650;color:var(--teal)}}section{{margin-top:30px;border-top:1px solid var(--line);padding-top:22px}}h2{{font-size:24px;line-height:1.2;margin:0 0 15px;letter-spacing:-.5px}}h3{{font-size:18px;margin:20px 0 10px}}p{{margin:10px 0}}ul{{padding-left:22px}}.flow{{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin:18px 0}}.flow div{{background:#eaf6f3;border:1px solid #c0e4db;border-radius:8px;padding:12px;font-size:13px}}.flow strong{{display:block;color:#006456;margin-bottom:4px}}.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:15px 0}}.cards div{{border:1px solid var(--line);border-radius:10px;padding:15px;display:flex;flex-direction:column;gap:3px}}.cards strong{{font-size:30px;color:#007c6e;line-height:1.2}}small{{font-size:12px;color:var(--muted)}}table{{border-collapse:collapse;width:100%;margin:15px 0;font-size:13px;text-align:left}}th{{background:#e6efef;color:#24444d;padding:10px;font-weight:650}}td{{border-bottom:1px solid #e2ebed;padding:10px;vertical-align:top}}.scroll{{overflow-x:auto}}.barrow{{display:grid;grid-template-columns:180px 1fr 66px;align-items:center;gap:14px;margin:11px 0;font-size:13px}}.track{{background:#e8efef;height:21px;display:flex;border-radius:4px;overflow:hidden}}.track i{{display:block;height:100%}}.done{{background:#119582}}.comp{{background:#5b94cf}}.unresolved{{background:#b87750}}.legend{{display:flex;gap:19px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin:12px 0}}.legend i{{display:inline-block;width:10px;height:10px;margin-right:5px;border-radius:2px}}.note,.source,.warning{{font-size:13px;color:var(--muted);padding:12px;background:#eff5f6;border-radius:8px;overflow-wrap:anywhere}}.warning{{background:#fff2dc;color:#714c13}}code{{background:#f0f5f5;padding:2px 5px;overflow-wrap:anywhere}}footer{{color:var(--muted);font-size:12px;margin-top:30px}}@media(max-width:680px){{main{{margin:0;padding:15px;border-radius:0}}header{{padding:22px}}.flow{{grid-template-columns:1fr}}.cards{{grid-template-columns:repeat(2,1fr)}}.barrow{{grid-template-columns:115px 1fr 45px;gap:7px}}}}@media print{{body{{background:white}}main{{margin:0;max-width:none;padding:12px;border:none}}header,.track,.legend i,.cards div,th{{print-color-adjust:exact;-webkit-print-color-adjust:exact}}section{{break-inside:auto}}table,tr,.cards,.barrow,.source{{break-inside:avoid}}h2,h3{{break-after:avoid}}}}
</style></head><body><main>
<header><div class="kicker">INTELLIGENT DATABASE SYSTEMS | Academic project | v{e(data["version"])}</div><h1>DataAfterlife</h1><p>An Adaptive, Risk-Aware Framework for Business-Aware Database Recovery and Cross-System Compensation</p><p>Engineering implementation, reproducible experiment and project evidence</p></header>
<section><h2>Abstract</h2><p>When business operations span independent database transactions, a local commit may succeed even when a later operation fails. This prototype coordinates a synthetic e-commerce checkout, records durable intent and service receipts, reconciles unknown effects, identifies affected dependencies, prioritizes business risk, simulates feasible recovery plans and verifies the final business state. A local advisory random forest forecasts short-window failure risk when sufficient telemetry exists. The shared safety verifier rejects unknown or inconsistent outcomes. A seeded PostgreSQL benchmark compares recovery policies using actual persisted observations.</p></section>
<section><h2>System architecture and workflow</h2><div class="flow"><div><strong>1. Checkout</strong>Server-priced product, quantity, stable key</div><div><strong>2. Durable saga</strong>Order, inventory, mock ledger and control journals</div><div><strong>3. Detect</strong>Reconcile receipts, dependency graph, weighted risk</div><div><strong>4. Decide</strong>Fresh what-if projections and safe ranked plan</div><div><strong>5. Verify</strong>Resume, compensate or wait; prove business invariants</div></div>
<div class="scroll"><table><thead><tr><th>Independent store</th><th>Responsibility</th></tr></thead><tbody><tr><td>Order DB</td><td>Products, frozen-price order and order status</td></tr><tr><td>Inventory DB</td><td>Available, held and committed stock; reservations</td></tr><tr><td>Payment DB</td><td>Simulated captures/refunds and mock ledger; no real money</td></tr><tr><td>Control DB</td><td>Saga, step attempts, jobs, fencing, incidents, risk, plans, prediction and audit</td></tr></tbody></table></div>
<p><b>Input:</b> a demo customer, SKU, quantity and idempotency key; optionally a bounded injected failure and explicit approved plan. <b>Output:</b> linked saga/timeline, assessed risk, graph impact, candidate decisions, real journal and verified COMPLETED/COMPENSATED or unresolved outcome. A safety gate never approves stale/unknown work.</p><p><b>Stack:</b> Python/FastAPI, PostgreSQL 17 with four Alembic histories, SQLAlchemy, Random Forest via scikit-learn, React/Vite/Bootstrap, Docker Compose and PowerShell. CPU only.</p></section>
<section><h2>Recovery and verification methodology</h2><ul><li>Durable dispatch intentions, stable command IDs, local receipts and outbox distinguish committed effects from missing acknowledgements.</li><li>Leases, fencing and bounded retry/recheck enforce an authoritative execution prefix. A fresh worker reconciles prior effects before replay.</li><li>Dependency reachability and five weighted risk factors support queue priority; aging prevents starvation. Compare resume, reconcile, compensate, wait and manual candidates after hard safety screening.</li><li>What-if projections use deep copies; execution requires an explicit matching fresh snapshot. Verification reads the real order, stock and mock ledger across stores. Unknown outcomes remain unresolved.</li></ul></section>
<section><h2>Isolated recovery experiments</h2><p>Fixed retry, fixed saga and ranked DataAfterlife share invariant safety logic. Four ablations isolate advisory polling, FIFO priority, conservative dependency impact and fixed plan preference. A unique Docker project runs paired seeded workload cases on independent ports; no production/demo reset. Reported verification requires persisted and independent checks. Timing and cost are measured from durable facts. Wilson and repeat-cluster bootstrap intervals are computed when applicable.</p>{stats}</section>
<section><h2>Prediction dataset and evaluation</h2>{model_html}</section>
<section><h2>Limitations and next work</h2><ul><li>The exported study is local and synthetic. A one-repeat pilot cannot establish statistical significance, production resilience or the benefit of each unmeasured ablation. Run all arms and faults with repeated matched trials.</li><li>Prediction is advisory; sparse windows may not produce any RF scores, and held-out performance can have many false alerts. Real labeled operational telemetry and calibration are future research.</li><li>Benchmark F7/F8 are durable worker-identity interruptions, not OS-kill performance tests; separate integration tests cover process restart. Simulated failures are not real infrastructure failures.</li><li>No production RBAC, real payment provider, external source validation or fresh-machine release acceptance is claimed. Re-check local database tests and browser evidence before submission.</li></ul></section>
<section><h2>Reproduction</h2><p>See README.md for setup, docs/faculty-demo-guide.md for the live review and experiments/README.md for exact protocol. Execute the same quick benchmark with <code>scripts/run-experiments.ps1 -UseSystemPython -Quick -Repeats 1</code> from PowerShell, then compare the stored manifest. Run the full two-repeat pilot before an extended 30-repeat study. Open the Faculty Demo page at <a href="http://127.0.0.1:8000/dashboard/#faculty">localhost dashboard</a>.</p><p>The generated report checks artifact consistency, not current database readiness. Run <code>scripts/check-release.ps1 -UseSystemPython -Live</code> with the updated API running for a read-only local readiness check.</p></section>
<footer>Evidence export checked at {e(data["checked_at"])} (UTC). No measured result generated by this report itself. See the original JSON and CSVs for reproducibility.</footer></main></body></html>'''


def main():
    data = release_evidence()
    dest = ROOT / "artifacts" / "release"
    dest.mkdir(parents=True, exist_ok=True)
    report = dest / "DataAfterlife_Project_Report.html"
    evidence = dest / "release-evidence.json"
    report.write_text(render(data), encoding="utf-8")
    evidence.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
    print(report)
    print(evidence)
    return 0 if data["benchmark"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
