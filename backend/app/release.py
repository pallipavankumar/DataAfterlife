"""Read-only release evidence checks. A validated export is not a new database run."""
import argparse
import csv
import json
import re
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
from urllib.error import HTTPError
from uuid import UUID
from app import __version__
from app.config import ROOT
from app.experiments.design import STRATEGIES, SCENARIOS, workload, workload_hash, strategy_order
from app.experiments.metrics import report_summary
from app.experiments.reports import read_report

DATA_FILES = ("transactions.csv", "events.csv", "faults.csv", "probes.csv", "telemetry_windows.csv")
CSV_EXPORTS = {"cases.csv": "rows", "strategies.csv": "strategies", "scenarios.csv": "scenarios", "paired.csv": "paired"}


def digest(path):
    with path.open("rb") as file:
        return sha256(file.read()).hexdigest()


def validate_report(report):
    """Recompute the experiment design and aggregate metrics from real saved rows.
    Validate structure, not cryptographic provenance or current store contents.
    """
    issues = []
    try:
        m = report["manifest"]
        strategies, scenarios = m["strategies"], m["scenarios"]
        repeats, seed = m["repeats"], m["seed"]
        if (not strategies or len(set(strategies)) != len(strategies)
                or not set(strategies) <= set(STRATEGIES)):
            return ["Invalid strategy set."]
        batches = workload(seed, repeats, scenarios)
        cases = {x.case_id: x for batch in batches for x in batch}
        if m["workload_hash"] != workload_hash(batches) or m["workload"] != [[asdict(x) for x in b] for b in batches]:
            issues.append("Seeded workload does not match the manifest.")
        if m["strategy_order"] != [strategy_order(seed, i, strategies) for i in range(repeats)]:
            issues.append("Strategy order differs from the seeded design.")
        expected = {(i, s) for i in range(repeats) for s in strategies}
        observations = report["batch_observations"]
        observed = {(o["repeat"], o["strategy"]) for o in observations}
        if len(observed) != len(observations) or not observed <= expected:
            issues.append("Invalid or duplicate observed batches.")
        if (report["expected_batches"] != len(expected) or report["completed_batches"] != len(observations)):
            issues.append("Batch counts disagree.")
        if report["status"] != "COMPLETED" or observed != expected:
            issues.append("Experiment is incomplete.")
        expected_rows = {(strategy, case.case_id) for (i, strategy) in observed for case in batches[i]}
        rows = report["rows"]
        actual_rows = {(r["strategy"], r["case_id"]) for r in rows}
        if len(actual_rows) != len(rows) or expected_rows != actual_rows:
            issues.append("Missing, unexpected or duplicate matched cases.")
        if len({r["saga_id"] for r in rows}) != len(rows):
            issues.append("Saga identities repeat across cases.")
        for r in rows:
            c = cases[r["case_id"]]
            if (r["repeat"], r["scenario"], r["quantity"], r["amount_minor"], r["fault_count"]) != (
                    c.repeat, c.scenario, c.quantity, c.quantity*c.price_minor, c.fault_count):
                issues.append("Case parameters do not match the seeded workload.")
                break
        for r in rows:
            verified = (r["final_state"] in ("COMPLETED", "COMPENSATED")
                        and r["verification"] == "PASS" and r["stored_verification"] == "PASS"
                        and r["duplicate_effects"] == 0 and
                        (r["scenario"] == "H0" or (r["fault_observed"] and r["incident_status"] == "RESOLVED")))
            if type(r["verified"]) is not bool or r["verified"] != verified:
                issues.append("A verified label disagrees with its stored evidence.")
                break
        for k, v in report_summary(rows, strategies, scenarios).items():
            if report[k] != v:
                issues.append("Stored aggregates do not reproduce from case rows.")
                break
    except (KeyError, TypeError, ValueError, IndexError, ArithmeticError):
        issues.append("Malformed experiment evidence.")
    return issues


def validate_exports(directory, report):
    """Check CSV content against report rows, not just file existence."""
    issues = []
    for filename, key in CSV_EXPORTS.items():
        try:
            rows = report[key]
            with (directory / filename).open(encoding="utf-8-sig", newline="") as file:
                exported = list(csv.DictReader(file))
            if len(exported) != len(rows):
                issues.append(filename + ": row count differs.")
                continue
            for a, b in zip(exported, rows):
                expected = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else "" if v is None else str(v)
                            for k, v in b.items()}
                if a != expected:
                    issues.append(filename + ": exported values differ.")
                    break
        except (OSError, ValueError, KeyError, TypeError):
            issues.append(filename + ": missing or unavailable.")
    try:
        if (directory / "plots.html").stat().st_size == 0:
            issues.append("plots.html: empty.")
    except OSError:
        issues.append("plots.html: missing.")
    return issues


def eligible_report(root):
    """Prefer complete, structurally coherent reports with broader coverage and repeats.
    Never mix runs or display partial results as a completed study.
    """
    valid = []
    rejected = 0
    if not root.is_dir():
        return None, 0
    for directory in root.iterdir():
        try:
            ident = str(UUID(directory.name))
        except ValueError:
            continue
        if not directory.is_dir() or directory.name != ident or directory.resolve().parent != root.resolve():
            continue
        report = read_report(ident, root)
        if not report or validate_report(report):
            rejected += 1
            continue
        m = report["manifest"]
        if (not {"fixed_retry", "fixed_saga", "proposed"} <= set(m["strategies"])
                or validate_exports(directory, report)):
            rejected += 1
            continue
        full = set(m["strategies"]) == set(STRATEGIES) and set(m["scenarios"]) == set(SCENARIOS)
        valid.append((full, m["repeats"] * len(m["scenarios"]) * len(m["strategies"]), str(report["updated_at"]), report))
    return (max(valid, key=lambda row: row[:3])[3] if valid else None), rejected


def evidence_summary(report):
    m = report["manifest"]
    rows = report["rows"]
    affected = [r for r in rows if r["scenario"] != "H0"]
    healthy = [r for r in rows if r["scenario"] == "H0"]
    model_windows = sum(b["model_samples"] for b in report["batch_observations"])
    warnings = sum(b["warnings"] for b in report["batch_observations"])
    all_arms = set(m["strategies"]) == set(STRATEGIES)
    all_scenarios = set(m["scenarios"]) == set(SCENARIOS)
    fault_count = sum(r["fault_observed"] for r in affected)
    dup_observed = sum(r["duplicate_effects"] is not None for r in rows)
    dup = sum(r["duplicate_effects"] or 0 for r in rows)
    all_healthy = bool(healthy) and all(r["verified"] for r in healthy)
    proposed = [r for r in affected if r["strategy"] == "proposed"]
    # Valid artifact does not imply safe or successful results.
    protocol_ok = fault_count == len(affected) and dup_observed == len(rows) and dup == 0 and all_healthy
    return {
        "experiment_id": m["experiment_id"], "finished_at": m.get("finished_at"), "seed": m["seed"],
        "repeats": m["repeats"], "scenario_count": len(m["scenarios"]), "strategy_count": len(m["strategies"]),
        "scenarios": m["scenarios"], "complete": True, "affected": len(affected), "healthy": len(healthy),
        "healthy_verified": sum(r["verified"] for r in healthy), "fault_observed": fault_count,
        "duplicate_effects": dup, "duplicate_observed": dup_observed, "measured_cases": len(rows),
        "proposed_verified": sum(r["verified"] for r in proposed), "proposed_n": len(proposed),
        "strategy_metrics": report["strategies"], "paired": report["paired"],
        "workload_hash": m["workload_hash"], "source_hash": m.get("source_hash"), "model_version": m.get("model_version"),
        "model_windows": model_windows, "warnings": warnings, "all_arms": all_arms, "all_scenarios": all_scenarios,
        "protocol_checks_pass": protocol_ok, "research_configuration": all_arms and all_scenarios and m["repeats"] >= 30,
        "warmup_seconds": m["warmup_seconds"], "completed_batches": report["completed_batches"],
    }


def dashboard_check(root):
    try:
        dist = root / "frontend" / "dist"
        html = (dist / "index.html").read_text(encoding="utf-8")
        assets = re.findall(r'(?:src|href)="(/dashboard/assets/[^"]+)"', html)
        return ({Path(asset).suffix for asset in assets} >= {".js", ".css"} and
                all(re.fullmatch(r"/dashboard/assets/[A-Za-z0-9_.-]+", asset) and
                    (dist / asset.removeprefix("/dashboard/")).is_file() for asset in assets))
    except OSError:
        return False


def model_evidence(root):
    """Integrity checks only, do not deserialize pickles or claim model readiness."""
    data_dir = root / "datasets" / "generated"
    ml_dir = root / "artifacts" / "ml"
    dataset_ok = model_ok = False
    dataset = model = None
    try:
        d = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
        hashes = {name: digest(data_dir / name) for name in DATA_FILES}
        dataset_ok = (d["source"] == "SYNTHETIC_ONLY" and hashes == d["hashes"] and
                      d["dataset_hash"] == sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest())
        if dataset_ok:
            dataset = {"runs": d["runs"], "row_counts": d["row_counts"], "dataset_hash": d["dataset_hash"]}
    except (OSError, ValueError, TypeError, KeyError):
        dataset_ok = False
    if dataset_ok:
        try:
            from math import isfinite
            m = json.loads((ml_dir / "manifest.json").read_text(encoding="utf-8"))
            model_ok = (m["source"] == "SYNTHETIC_ONLY" and m["dataset_hash"] == dataset["dataset_hash"]
                        and m["model_sha256"] == digest(ml_dir / "model.joblib"))
            for key in ("random_forest", "error_rate_threshold"):
                for field in ("precision", "recall", "f1", "pr_auc_average_precision", "false_alerts_per_100_windows"):
                    value = m["heldout"][key][field]
                    model_ok = model_ok and type(value) in (int, float) and isfinite(value) and 0 <= value <= (100 if field == "false_alerts_per_100_windows" else 1)
            if model_ok:
                model = {"model_version": m["model_version"], "source": m["source"], "horizon_s": m["horizon_s"],
                         "heldout": m["heldout"], "model_sha256": m["model_sha256"]}
        except (OSError, ValueError, TypeError, KeyError):
            model_ok = False
    return {"dataset_integrity": dataset_ok, "model_integrity": model_ok,
            "dataset": dataset, "model": model}


def release_evidence(root=ROOT):
    root = Path(root)
    report, rejected = eligible_report(root / "artifacts" / "experiments")
    benchmark = evidence_summary(report) if report else None
    return {"version": __version__, "checked_at": datetime.now(timezone.utc).isoformat(),
            "dashboard_bundle": dashboard_check(root), "benchmark": benchmark, "excluded_reports": rejected,
            **model_evidence(root), "scope": "LOCAL_FILE_INTEGRITY_AND_REPORT_CONSISTENCY",
            "limitations": ["Saved benchmark evidence describes the earlier run, not current database health.",
                            "Local checks cannot prove authenticity against someone who can rewrite all files.",
                            "Synthetic faults, simulated payments and an uncalibrated advisory model are not production validation."]}


def live_probe():
    """Optional GET-only loopback preflight; no redirects and no proxy."""
    from urllib.request import HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    opener = build_opener(ProxyHandler({}), NoRedirect())
    def read(path):
        with opener.open("http://127.0.0.1:8000" + path, timeout=4) as response:
            return json.load(response)
    try:
        live = read("/health/live")
        try:
            health = read("/health/ready")
        except HTTPError as exc:
            if exc.code != 503:
                raise
            health = json.load(exc)
        return {"reachable": True, "version": live["version"], "ready": health["ready"],
                "ready_count": health["ready_count"], "total_stores": health["total_stores"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"reachable": False, "ready": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Also check the currently running loopback API (GET only).")
    args = parser.parse_args()
    result = release_evidence()
    if args.live:
        result["live"] = live_probe()
    print(json.dumps(result, indent=2))
    benchmark = result["benchmark"]
    return 0 if (result["dashboard_bundle"] and result["dataset_integrity"] and result["model_integrity"]
                 and benchmark and benchmark["protocol_checks_pass"]
                 and (not args.live or (result["live"]["ready"] and result["live"]["version"] == __version__))) else 1


if __name__ == "__main__":
    raise SystemExit(main())
