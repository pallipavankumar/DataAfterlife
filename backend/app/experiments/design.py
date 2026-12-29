"""Seeded benchmark configuration and safe strategy selection."""
from dataclasses import dataclass, asdict
from random import Random
from hashlib import sha256
import json

STRATEGIES = {
    "fixed_retry": "B1 Fixed retry",
    "fixed_saga": "B2 Fixed saga",
    "proposed": "P DataAfterlife",
    "no_predictor": "P - predictor",
    "fifo_priority": "P - risk priority",
    "no_graph": "P - graph impact",
    "no_ranking": "P - plan ranking",
}
SCENARIOS = ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8")
TERMINAL = {"COMPLETED", "COMPENSATED"}
PREDICTOR_STRATEGIES = {"proposed", "fifo_priority", "no_graph", "no_ranking"}
PORTS = {"order": 56431, "inventory": 56432, "payment": 56433, "control": 56434}

@dataclass(frozen=True)
class Case:
    case_id: str
    repeat: int
    scenario: str
    fault_count: int
    quantity: int
    price_minor: int
    initial_stock: int = 20


def workload(seed, repeats, scenarios=SCENARIOS):
    if not 0 <= seed <= 2**63 - 1 or not 1 <= repeats <= 30:
        raise ValueError("Seed must be nonnegative; repeats must be 1..30.")
    if not scenarios or len(set(scenarios)) != len(scenarios) or set(scenarios)-set(SCENARIOS):
        raise ValueError("Select distinct fault scenarios F1..F8.")
    batches = []
    for repeat in range(repeats):
        rng = Random(f"dataafterlife-v1:{seed}:{repeat}")
        order = list(scenarios)
        rng.shuffle(order)
        batch = [Case(f"{repeat:02d}-H0", repeat, "H0", 0, 1, 249900)]
        for scenario in order:
            count = rng.randint(1, 3) if scenario in ("F1", "F3", "F4", "F5") else 1
            batch.append(Case(f"{repeat:02d}-{scenario}", repeat, scenario, count,
                              rng.randint(1, 3), rng.choice((249900, 1500000, 5500000))))
        batches.append(batch)
    return batches


def workload_hash(batches):
    return sha256(json.dumps([[asdict(x) for x in b] for b in batches],
                             sort_keys=True, separators=(",",":")).encode()).hexdigest()


def strategy_order(seed, repeat, strategies):
    order = list(strategies)
    Random(f"strategy-order:{seed}:{repeat}").shuffle(order)
    return order


def choose_plan(strategy, batch):
    """Only select fresh, eligible terminal plans. Nonterminal handling uses the
    existing bounded worker; no alternative may override safety."""
    if strategy == "fixed_retry" or not batch.get("fresh") or not batch.get("snapshot_stable"):
        return None
    eligible = {p["plan_type"]: p for p in batch["candidates"]
                if p["status"] in ("ELIGIBLE","SELECTED") and p["plan_type"] in
                ("RESUME_FORWARD","RECONCILE_ONLY","COMPENSATE")
                and not p.get("execution_run_id")}
    if strategy == "fixed_saga":
        return eligible.get("COMPENSATE")
    if strategy == "no_ranking":
        return next((eligible[k] for k in ("RECONCILE_ONLY","RESUME_FORWARD","COMPENSATE")
                     if k in eligible), None)
    return next((p for p in eligible.values() if p["plan_id"] == batch.get("recommended_plan_id")), None)


def queue_key(strategy, row):
    """Match production risk/aging semantics for due work, including manual
    incidents eligible for one operator decision. Graph ablation replaces ONLY
    dependency contribution with conservative full-workflow impact."""
    age = row["age_seconds"]
    due = row["due_at"]
    created = row["created_at"]
    identity = str(row["saga_id"])
    if strategy in ("fixed_retry","fixed_saga","fifo_priority"):
        return (0, due, created, identity)
    if age >= 30:
        return (0, due, created, identity)
    risk = float(row.get("risk_score") or 0)
    if strategy == "no_graph" and row.get("risk_factors"):
        factors = row["risk_factors"]
        # Stored assessment still truthful; no graph/eligibility bypass.
        risk = risk - float(factors.get("contributions",{}).get("dependency",0)) + 100*float(factors.get("weights",{}).get("dependency",0))
    return (1, -risk, row.get("detected_at") or created, due, created, identity)
