"""Actual measured benchmark aggregation. Unresolved and unknown never pass."""
from collections import Counter, defaultdict
from random import Random
from math import sqrt
from statistics import median
from app.prediction.features import quantile
from app.experiments.design import STRATEGIES, SCENARIOS


def wilson(successes, n):
    if not n:
        return None
    z = 1.95996398454
    p = successes/n
    denom = 1+z*z/n
    center = (p+z*z/(2*n))/denom
    radius = z*sqrt(p*(1-p)/n+z*z/(4*n*n))/denom
    return [max(0,center-radius),min(1,center+radius)]


def clustered_ci(affected):
    """Within a batch, faults share a scheduler. Resample repeat clusters
    rather than treating different scenarios as independent replicates."""
    if not affected:
        return None, "not measured"
    if len({r["scenario"] for r in affected}) == 1:
        return wilson(sum(r["verified"] for r in affected), len(affected)), "Wilson"
    clusters=defaultdict(list)
    for row in affected:
        clusters[row["repeat"]].append(row)
    if len(clusters)<2:
        return None, "requires at least 2 repeat clusters"
    totals=[(sum(r["verified"] for r in group),len(group)) for group in clusters.values()]
    rng=Random(49104)
    estimates=[]
    for _ in range(1000):
        draw=rng.choices(totals,k=len(totals))
        estimates.append(sum(x[0] for x in draw)/sum(x[1] for x in draw))
    return [quantile(estimates,.025),quantile(estimates,.975)], "repeat-cluster bootstrap (1000 draws)"


def timings(values):
    observed = [v for v in values if v is not None]
    return {"n":len(observed),"median_ms":median(observed) if observed else None,
            "p95_ms":quantile(observed,.95)}


def summarize(rows):
    affected = [r for r in rows if r["scenario"]!="H0"]
    n=len(affected)
    verified = [r for r in affected if r["verified"]]
    completed = sum(r["final_state"]=="COMPLETED" for r in verified)
    compensated = sum(r["final_state"]=="COMPENSATED" for r in verified)
    duplicates = [r["duplicate_effects"] for r in affected if r["duplicate_effects"] is not None]
    healthy=[r for r in rows if r["scenario"]=="H0"]
    interval, method=clustered_ci(affected)
    return {"n":n,"verified":len(verified),"success_rate":len(verified)/n if n else None,
            "success_ci95":interval,"ci_method":method,"completed":completed,"compensated":compensated,
            "unresolved":n-len(verified),"manual_rate":(n-len(verified))/n if n else None,
            "manual_required":sum(r["final_state"]=="MANUAL_REQUIRED" for r in affected),
            "consistency_rate":len(verified)/n if n else None,
            "unknown_final":sum(r["verification"]=="UNKNOWN" for r in affected),
            "undetected":sum(r["detection_ms"] is None for r in affected),
            "fault_not_observed":sum(not r["fault_observed"] for r in affected),
            "duplicates":sum(duplicates) if duplicates else None,"duplicate_observed_n":len(duplicates),
            "refund_minor":sum(r["refund_minor"] for r in affected if r["refund_minor"] is not None),
            "refund_observed_n":sum(r["refund_minor"] is not None for r in affected),
            "cancelled":sum(r["cancelled"] is True for r in affected),
            "mean_cost":sum(r["policy_cost"] for r in affected if r["policy_cost"] is not None)/sum(r["policy_cost"] is not None for r in affected) if any(r["policy_cost"] is not None for r in affected) else None,
            "detection":timings(r["detection_ms"] for r in affected),
            "recovery":timings(r["recovery_ms"] for r in verified),
            "decision":timings(r["decision_ms"] for r in affected if r["decision_count"]),
            "hold":timings(r["stock_hold_ms"] for r in affected),
            "healthy_checkout":timings(r["checkout_ms"] for r in healthy if r["verified"]),
            "healthy_n":len(healthy),"healthy_verified":sum(r["verified"] for r in healthy),
            "plans":dict(Counter(r.get("chosen_plan") or "NONE" for r in affected))}


def paired_effects(rows, strategies):
    """Matched case IDs only: unmatched partial arms cannot bias a delta."""
    proposed={r["case_id"]:r for r in rows if r["strategy"]=="proposed" and r["scenario"]!="H0"}
    result=[]
    for strategy in strategies:
        if strategy=="proposed":
            continue
        other={r["case_id"]:r for r in rows if r["strategy"]==strategy and r["scenario"]!="H0"}
        matches=[(proposed[k],other[k]) for k in sorted(proposed.keys()&other.keys())]
        n=len(matches)
        both=[p["recovery_ms"]-b["recovery_ms"] for p,b in matches
              if p["verified"] and b["verified"] and p["recovery_ms"] is not None and b["recovery_ms"] is not None]
        pos=sum(p["verified"] and not b["verified"] for p,b in matches)
        neg=sum(b["verified"] and not p["verified"] for p,b in matches)
        result.append({"comparator":strategy,"paired_n":n,
                       "proposed_only":pos,"comparator_only":neg,
                       "delta_percentage_points":100*(pos-neg)/n if n else None,
                       "both_verified_n":len(both),"median_recovery_delta_ms":median(both) if both else None})
    return result


def report_summary(rows, strategies, scenarios):
    return {"strategies":[{"strategy":strategy,"label":STRATEGIES[strategy],**summarize([r for r in rows if r["strategy"]==strategy])}
                          for strategy in strategies],
            "paired":paired_effects(rows,strategies),
            "paired_scenarios":[{"scenario":scenario,**entry} for scenario in scenarios for entry in paired_effects([r for r in rows if r["scenario"]==scenario],strategies)],
            "scenarios":[{"strategy":strategy,"label":STRATEGIES[strategy],"scenario":scenario,
                          **summarize([r for r in rows if r["strategy"]==strategy and r["scenario"]==scenario])}
                         for scenario in scenarios for strategy in strategies]}
