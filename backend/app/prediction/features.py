"""Shared trailing-window feature contract for simulation and live observations."""
from math import ceil
from statistics import mean
from datetime import timedelta

SERVICES = ("order", "inventory", "payment")
WINDOW_S = 60
HORIZON_S = 30
STRIDE_S = 10
NUMERIC = ("request_count", "error_fraction", "timeout_fraction", "p95_latency_ms",
           "deadlock_count", "retry_count", "queue_depth", "available_fraction", "active_saga_count")
FEATURES = ("service", *NUMERIC)
SCHEMA_VERSION = "telemetry-v1"


def quantile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered)-1)*q
    lo, hi = int(pos), ceil(pos)
    return float(ordered[lo]+(ordered[hi]-ordered[lo])*(pos-lo))


def in_window(rows, endpoint):
    """No event from the future or from the open left boundary."""
    start = endpoint-timedelta(seconds=WINDOW_S)
    return [row for row in rows if start < row["observed_at"] <= endpoint]


def aggregate(service, endpoint, attempt_rows, sample_rows):
    events = in_window(attempt_rows, endpoint)
    probes = in_window(sample_rows, endpoint)
    n = len(events)
    latency = [float(e["latency_ms"]) for e in events if e.get("latency_ms") is not None]
    ready = [int(p["ready"]) for p in probes if p.get("ready") is not None]
    queues = [p["queue_depth"] for p in probes if p.get("queue_depth") is not None]
    active = [p["active_saga_count"] for p in probes if p.get("active_saga_count") is not None]
    result={"service":service,"request_count":n,
            "error_fraction":sum(e["outcome"] in ("FAILED","UNKNOWN") for e in events)/n if n else None,
            "timeout_fraction":sum("TIMEOUT" in (e.get("error_code") or "") for e in events)/n if n else None,
            "p95_latency_ms":quantile(latency,.95),
            "deadlock_count":sum("DEADLOCK" in (e.get("error_code") or "") for e in events),
            "retry_count":sum((e.get("attempt_no") or 1)>1 for e in events),
            "queue_depth":float(mean(queues)) if queues else None,
            "available_fraction":float(mean(ready)) if ready else None,
            "active_saga_count":float(mean(active)) if active else None}
    newest=max((p["observed_at"] for p in probes if p.get("ready") is not None),default=None)
    oldest=min((p["observed_at"] for p in probes if p.get("ready") is not None),default=None)
    coverage=(newest-oldest).total_seconds() if newest and oldest else 0
    age=(endpoint-newest).total_seconds() if newest else None
    quality={"sample_count":len(ready),"event_count":n,"latency_count":len(latency),
             "coverage_s":coverage,"latest_sample_age_s":age,
             "missing_features":[k for k in NUMERIC if result[k] is None],
             "eligible":len(ready)>=3 and coverage>=30 and age is not None and age<=20 and n>=1}
    return result,quality


def future_label(endpoint, onset_times):
    """Ground truth only. Active outages do not become new future onsets."""
    return int(any(endpoint < t <= endpoint+timedelta(seconds=HORIZON_S) for t in onset_times))
