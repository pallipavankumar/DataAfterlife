"""Read-only operator views. Every business query runs in a read-only transaction."""
from copy import deepcopy
from datetime import datetime, timezone


from app.planner import compare
from app.services.commands import DomainRejected
from app.snapshot import readonly, row, rows, capture_snapshot, historical_attempts


def projection(facts):
    ledger = facts.get("ledger")
    def total(kind):
        if ledger is not None:
            return sum(e["amount_minor"] for e in ledger if e["type"] == kind)
    captured, refunded = total("CAPTURE"), total("REFUND")
    return dict(order_state=(facts.get("order") or {}).get("state"),
                payment_state=(facts.get("payment") or {}).get("state"),
                reservation_state=(facts.get("reservations") or [{}])[0].get("state"),
                captured_minor=captured, refunded_minor=refunded,
                net_payment_minor=captured-refunded if ledger is not None else None,
                stock={k: facts["stock"][k] for k in ("available", "reserved", "sold")}
                if facts.get("stock") else None)


def sandbox(snapshot, scenario="baseline", history=None):
    """No action payloads, identities, approval tokens or executable plan IDs leave this view."""
    copy = deepcopy(snapshot)
    control, stores = copy["data"]["control"], copy["data"]["stores"]
    before = projection({k: v for store in stores.values() for k, v in store["facts"].items()})
    if scenario == "no_compensation":
        control["policy"]["settings"]["allow_compensation"] = False
    elif scenario == "deadline":
        control["saga"]["deadline_expired"] = True
    elif scenario == "payment_offline":
        stores["payment"] = dict(status="UNAVAILABLE", facts={},
                                 receipts={"CAPTURE_PAYMENT": {"status": "UNKNOWN"}})
    elif scenario != "baseline":
        raise ValueError("Unknown scenario")
    decision = compare(copy, history)
    candidates = [dict(plan_type=c["plan_type"], status=c["status"],
                       reasons=[r["message"] for r in c["reasons"]],
                       actions=[a["action"] for a in c["actions"]],
                       result=c["simulation"], score=c["score"],
                       estimated_ms=c["components"].get("estimated_ms"),
                       source=c["components"].get("data_sufficiency"))
                  for c in decision["candidates"]]
    return dict(scenario=scenario, before=before, candidates=candidates,
                selected=decision["selected_plan_type"], stable=snapshot["snapshot_stable"],
                unavailable=[name for name, s in snapshot["data"]["stores"].items() if s["status"] != "READY"],
                observed_at=datetime.now(timezone.utc))


def rehearse(engines, incident_id, scenario):
    snap = capture_snapshot(engines, incident_id)
    history = historical_attempts(engines["control"], snap["data"]["control"]["saga"]["saga_id"])
    return sandbox(snap, scenario, history)


# Project only the fields that a dashboard operator needs.
SCOPE = """
SELECT s.saga_id,s.state,s.version,s.deadline,s.created_at,
 s.request_json->>'customer_id' AS customer,s.request_json->>'sku' AS sku,
 (s.request_json->>'quantity')::int AS quantity,(s.request_json->>'amount_minor')::bigint AS amount,
 i.incident_id
FROM sagas s LEFT JOIN LATERAL (
 SELECT incident_id FROM incidents WHERE saga_id=s.saga_id AND status<>'RESOLVED'
 ORDER BY detected_at DESC, incident_id LIMIT 1
) i ON TRUE
ORDER BY (i.incident_id IS NOT NULL) DESC,s.updated_at DESC,s.saga_id
LIMIT 101 OFFSET :offset
"""
CHECKS = {
    "order": """SELECT saga_id,state AS order_state,amount_minor AS order_amount
                FROM orders WHERE saga_id=ANY(CAST(:ids AS uuid[]))""",
    "inventory": """SELECT saga_id,sum(qty) FILTER (WHERE state='HELD') AS held,
                count(*) AS reservations,min(state) AS reservation_state,min(sku) AS sku_found,
                sum(qty) AS qty_found FROM reservations
                WHERE saga_id=ANY(CAST(:ids AS uuid[])) GROUP BY saga_id""",
    "payment": """SELECT p.saga_id,p.state AS payment_state,p.amount_minor AS payment_amount,
                count(*) FILTER (WHERE l.type='CAPTURE') AS captures,
                count(*) FILTER (WHERE l.type='REFUND') AS refunds,
                coalesce(sum(l.amount_minor) FILTER (WHERE l.type='CAPTURE'),0)::bigint AS captured,
                coalesce(sum(l.amount_minor) FILTER (WHERE l.type='REFUND'),0)::bigint AS refunded
                FROM payments p LEFT JOIN ledger l USING(payment_id)
                WHERE p.saga_id=ANY(CAST(:ids AS uuid[]))
                GROUP BY p.saga_id,p.state,p.amount_minor"""
}


def assess(item, now):
    state, order, payment = item["state"], item.get("order_state"), item.get("payment_state")
    captured, refunded = item.get("captured", 0), item.get("refunded", 0)
    held, amount = int(item.get("held") or 0), item["amount"]
    net = captured - refunded
    terminal = state in ("COMPLETED", "COMPENSATED")
    overdue = not terminal and now >= item["deadline"]
    stalled = overdue or bool(item["incident_id"]) or state in ("FAILED", "MANUAL_REQUIRED")
    problems = []
    if overdue:
        problems.append("Recovery deadline passed")
    if order and item["order_amount"] != amount:
        problems.append("Order amount differs from checkout")
    if payment and (item["payment_amount"] != amount or item["captures"] != 1
                    or captured != amount or item["refunds"] != int(payment == "REFUNDED")
                    or refunded != (amount if payment == "REFUNDED" else 0)):
        problems.append("Payment and ledger disagree")
    if item.get("reservations") and (item["reservations"] != 1 or item["sku_found"] != item["sku"]
                                      or item["qty_found"] != item["quantity"]):
        problems.append("Reservation differs from checkout")
    if held and not order:
        problems.append("Stock held without an order")
    if net > 0 and order != "CONFIRMED" and (stalled or terminal or order in (None, "CANCELLED")):
        problems.append("Captured payment without confirmed order")
    if payment == "REFUNDED" and order != "CANCELLED" and (stalled or terminal):
        problems.append("Refund without cancellation")
    if held and (stalled or terminal):
        problems.append("Stock still on hold")
    if state == "COMPLETED" and (order != "CONFIRMED" or payment != "CAPTURED"
                                 or item.get("reservation_state") != "COMMITTED"):
        problems.append("Completed checkout missing a required effect")
    if state == "COMPENSATED" and (order != "CANCELLED" or net != 0
                                  or item.get("reservation_state") not in (None, "RELEASED", "RESTOCKED")):
        problems.append("Compensation incomplete")
    return dict(saga_id=item["saga_id"], incident_id=item["incident_id"], sku=item["sku"],
                state=state, overdue=overdue, issues=problems,
                exposure_minor=max(0, net) if problems or stalled else 0,
                held=held if problems or stalled else 0, deadline=item["deadline"])


def _batch(engines, offset):
    with readonly(engines["control"]) as conn:
        scope = rows(conn, SCOPE, {"offset": offset})
    batch = {s["saga_id"]: s for s in scope[:100]}
    if batch:
        for service, sql in CHECKS.items():
            with readonly(engines[service]) as conn:
                for record in rows(conn, sql, {"ids": list(batch)}):
                    batch[record["saga_id"]].update(record)
    return batch, len(scope) > 100


def watch(engines, offset=0):
    # Do not infer zero exposure from an unavailable store or a changing checkout.
    first, _ = _batch(engines, offset)
    latest, more = _batch(engines, offset)
    now = datetime.now(timezone.utc)
    stable = [v for k, v in latest.items() if first.get(k) == v]
    alerts = [a for s in stable if (a := assess(s, now))["issues"] or s["incident_id"]]
    alerts.sort(key=lambda a: (-a["exposure_minor"], -a["overdue"], str(a["saga_id"])))
    customers = {s["saga_id"]: s["customer"] for s in stable}
    return dict(as_of=now, checked=len(stable), changing=len(latest)-len(stable),
                more=more, offset=offset, items=alerts,
                customers=len({customers[a["saga_id"]] for a in alerts}),
                overdue=sum(a["overdue"] for a in alerts),
                exposure_minor=sum(a["exposure_minor"] for a in alerts),
                held=sum(a["held"] for a in alerts))


RECEIPTS = """
SELECT r.committed_at AS at, r.action, r.command_id,
 r.result_json->'result'->>'state' AS state,
 r.result_json->'result'->>'amount_minor' AS amount,
 r.result_json->'result'->>'quantity' AS qty,
 (r.result_json->>'command_id'=r.command_id::text
  AND r.result_json->>'saga_id'=r.saga_id::text
  AND r.result_json->>'service'=:service AND r.result_json->>'action'=r.action
  AND (SELECT count(*) FROM outbox o WHERE o.command_id=r.command_id)=1
  AND EXISTS (SELECT 1 FROM outbox o WHERE o.command_id=r.command_id
      AND o.saga_id=r.saga_id AND o.event_id::text=r.result_json->>'event_id'
      AND o.event_type=r.action AND o.payload=r.result_json)) AS matched
FROM command_receipts r WHERE r.saga_id=:saga
"""
FIELDS = {"order": "order_state", "inventory": "reservation_state", "payment": "payment_state"}


def frames(events):
    """Replay receipt effects only. Control markers never apply a command twice."""
    state = dict(order_state=None, reservation_state=None, payment_state=None,
                 captured_minor=0, refunded_minor=0, held=0)
    result = []
    seen = set()
    for event in sorted(events, key=lambda e: (e["at"], str(e.get("command_id", "")))):
        svc, action = event["service"], event["action"]
        frame = {k: event.get(k) for k in ("at", "service", "action", "outcome", "detail", "command_id")}
        if "command_id" in event:
            if event["command_id"] in seen:
                continue
            seen.add(event["command_id"])
            if not event["matched"] or not event["state"]:
                raise DomainRejected("REPLAY_CONFLICT")
            state[FIELDS[svc]] = event["state"]
            if svc == "payment":
                if action not in ("CAPTURE_PAYMENT", "REFUND_PAYMENT") or not str(event["amount"]).isdigit():
                    raise DomainRejected("REPLAY_CONFLICT")
                field = "captured_minor" if action == "CAPTURE_PAYMENT" else "refunded_minor"
                state[field] += int(event["amount"])
            if svc == "inventory":
                if not str(event["qty"]).isdigit():
                    raise DomainRejected("REPLAY_CONFLICT")
                state["held"] = int(event["qty"]) if event["state"] == "HELD" else 0
            frame["outcome"] = "APPLIED"
        result.append({**frame, **state})
    return result


def replay(engines, saga_id):
    params = dict(saga=saga_id)
    with readonly(engines["control"]) as conn:
        info = row(conn, """SELECT version,request_json->>'sku' AS sku,created_at
                            FROM sagas WHERE saga_id=:saga""", params)
        if not info:
            raise DomainRejected("SAGA_NOT_FOUND")
        events = rows(conn, """
            SELECT observed_at AS at,service,operation AS action,outcome,
                   coalesce(error_code,payload->>'failed_step',payload->>'step') AS detail
            FROM events WHERE saga_id=:saga AND
                (operation IN ('INCIDENT','VERIFY_CHECKOUT','VERIFY_COMPENSATION','RECOVERY_FINISHED',
                               'RECONCILED_APPLIED','WAIT_AND_RECHECK','RECOVERY_WAIT')
                OR outcome IN ('UNKNOWN','FAILED','REJECTED'))
            ORDER BY observed_at,event_id""", params)
    events.insert(0, dict(at=info["created_at"], action="CHECKOUT_RECEIVED", service="control", outcome="RECEIVED"))
    for service in FIELDS:
        with readonly(engines[service]) as conn:
            records = rows(conn, RECEIPTS, {**params, "service": service})
            events.extend(dict(r, service=service) for r in records)
    with readonly(engines["control"]) as conn:
        current = row(conn, "SELECT version FROM sagas WHERE saga_id=:saga", params)
    return dict(sku=info["sku"], changing=not current or current["version"] != info["version"],
                frames=frames(events), as_of=datetime.now(timezone.utc))

