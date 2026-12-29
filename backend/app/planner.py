"""Pure candidate generation, copied-state simulation, safety gates and ranked objective."""
from copy import deepcopy
from math import isfinite
from uuid import UUID, uuid5
from app.coordinator import workflow_commands
from app.services.commands import command_id
from app.verification import evaluate

TERMINAL_PLANS = {"RESUME_FORWARD", "COMPENSATE", "RECONCILE_ONLY"}
PLAN_WEIGHTS = {"time": 0.35, "cost": 0.30, "disruption": 0.20, "failure": 0.15}
ESTIMATE_DEFAULTS = {
    "RESUME_FORWARD": (0.20, 0.30), "COMPENSATE": (0.40, 0.60),
    "RECONCILE_ONLY": (0.05, 0.05), "WAIT_AND_RECHECK": (0.10, 0.50),
    "MANUAL_REQUIRED": (1.0, 0.90),
}


class SimulationRejected(Exception):
    pass


def _problem(code, message, temporary=False):
    return {"code": code, "message": message, "temporary": temporary}


def _candidate(name, reasons=None, actions=None, result=None, components=None):
    eligible = not reasons
    return {"plan_type": name, "status": "ELIGIBLE" if eligible else "REJECTED",
            "reasons": reasons or [], "actions": actions or [], "simulation": result or {},
            "components": components or {}, "score": components["score"] if eligible and components else None}


def inspect_snapshot(snapshot: dict) -> dict:
    data = snapshot["data"]
    control, stores = data["control"], data["stores"]
    saga, incident, policy = control["saga"], control["incident"], control["policy"]["settings"]
    frozen = saga["request_json"]
    saga_id = UUID(saga["saga_id"])
    commands = workflow_commands(saga_id, frozen)
    states = {step["step_name"]: step for step in control["steps"]}
    facts = {k: deepcopy(v) for store in stores.values() for k, v in store.get("facts", {}).items()}
    receipts = {k: v for store in stores.values() for k, v in store.get("receipts", {}).items()}
    issues = []
    if not snapshot["snapshot_stable"]:
        issues.append(_problem("SNAPSHOT_UNSTABLE", "The two read-only snapshots differed.", True))
    if incident["status"] == "RESOLVED" or saga["state"] in ("COMPLETED", "COMPENSATED"):
        issues.append(_problem("TERMINAL_OR_RESOLVED", "The incident or saga is already closed."))
    unavailable = [name for name, store in stores.items() if store["status"] != "READY"]
    if unavailable:
        issues.append(_problem("SERVICE_UNAVAILABLE", "Unreachable stores: " + ", ".join(unavailable), True))
    if any(job["status"] == "RUNNING" for job in control["jobs"]):
        issues.append(_problem("WORKER_ACTIVE", "A worker owns or may still be executing the saga.", True))
    if set(states) != {cmd.action for _, cmd in commands}:
        issues.append(_problem("INVALID_WORKFLOW", "Persisted steps do not match the checkout DAG."))
    applied = set()
    for service, command in commands:
        receipt = receipts.get(command.action, {"status": "UNKNOWN"})
        step = states.get(command.action, {})
        if step.get("command_id") != str(command.id):
            issues.append(_problem("COMMAND_ID_MISMATCH", f"{command.action}: persisted command identity differs."))
        status = receipt["status"]
        if status == "APPLIED":
            applied.add(command.action)
            if step.get("state") in ("PENDING", "FAILED", "COMPENSATED"):
                issues.append(_problem("STEP_RECEIPT_CONFLICT", f"{command.action}: receipt conflicts with step state."))
        elif status == "NOT_FOUND":
            if step.get("state") in ("DISPATCHED", "UNKNOWN"):
                issues.append(_problem("UNKNOWN_EFFECT", f"{command.action}: absent receipt is not proof of non-application for an uncertain dispatch.", True))
            elif step.get("state") == "SUCCEEDED":
                issues.append(_problem("MISSING_RECEIPT", f"{command.action}: acknowledged step has no receipt."))
        elif status == "UNKNOWN":
            issues.append(_problem("UNKNOWN_EFFECT", f"{command.action}: receipt read unavailable.", True))
        else:
            issues.append(_problem("RECEIPT_CONFLICT", f"{command.action}: receipt or outbox evidence inconsistent."))
    for name, store in stores.items():
        if store.get("unexpected_command_ids"):
            issues.append(_problem("UNEXPECTED_COMMANDS", f"{name}: effects outside the supported forward workflow."))
    if not unavailable:
        issues.extend(_validate_facts(saga_id, frozen, facts, receipts, applied))
    return {"saga_id": saga_id, "saga": saga, "incident": incident, "policy": policy, "frozen": frozen,
            "commands": commands, "states": states, "facts": facts, "applied": applied,
            "issues": issues, "receipts": receipts, "jobs": control["jobs"]}


def _validate_facts(saga: UUID, p: dict, facts: dict, receipts: dict, applied: set) -> list:
    problems = []
    def check(condition, code, message):
        if not condition:
            problems.append(_problem(code, message))
    sequence = [cmd.action for _, cmd in workflow_commands(saga, p)]
    check(applied == set(sequence[:len(applied)]), "DEPENDENCY_CONFLICT", "Applied receipts are not a valid forward prefix.")
    order, items = facts.get("order"), facts.get("items", [])
    reservations, stock = facts.get("reservations", []), facts.get("stock")
    payment, ledger = facts.get("payment"), facts.get("ledger", [])
    check(isinstance(p["quantity"], int) and p["quantity"] > 0 and p["unit_price_minor"] >= 0
          and p["amount_minor"] == p["quantity"] * p["unit_price_minor"],
          "INVALID_FROZEN_AMOUNT", "Frozen order amount or quantity is inconsistent.")
    order_expected = "CREATE_ORDER" in applied
    check(bool(order) == order_expected, "ORDER_RECEIPT_MISMATCH", "Order existence disagrees with create receipt.")
    if order:
        check(order["order_id"] == p["order_id"] and order["customer_id"] == p["customer_id"]
              and order["amount_minor"] == p["amount_minor"]
              and order["state"] == ("CONFIRMED" if "CONFIRM_ORDER" in applied else "PENDING")
              and order["version"] == (1 if "CONFIRM_ORDER" in applied else 0),
              "ORDER_STATE_MISMATCH", "Order identity, version, amount or state differs from acknowledged effects.")
        check(len(items) == 1 and items[0]["sku"] == p["sku"] and items[0]["qty"] == p["quantity"]
              and items[0]["unit_price_minor"] == p["unit_price_minor"], "LINE_ITEM_MISMATCH", "Frozen line item differs.")
    else:
        check(not items, "ORPHAN_ORDER_ITEMS", "Unexpected order items without an order.")
    reserve_expected = "RESERVE_STOCK" in applied
    check(len(reservations) == int(reserve_expected), "RESERVATION_MISMATCH", "Reservation count disagrees with reserve receipt.")
    if len(reservations) == 1:
        r = reservations[0]
        check(r["reservation_id"] == str(uuid5(saga, f"reservation:{p['sku']}"))
              and r["sku"] == p["sku"] and r["qty"] == p["quantity"]
              and r["state"] == ("COMMITTED" if "COMMIT_STOCK" in applied else "HELD")
              and r["version"] == (1 if "COMMIT_STOCK" in applied else 0),
              "RESERVATION_STATE_MISMATCH", "Reservation identity, version, quantity or state differs.")
    counts = [stock.get(key, -1) if stock else -1 for key in ("available", "reserved", "sold")]
    check(bool(stock) and all(isinstance(n, int) and n >= 0 for n in counts)
          and sum(counts) == stock["initial_total"], "STOCK_INVARIANT", "Stock conservation or nonnegative count failed.")
    if stock and reserve_expected:
        check(stock["sold" if "COMMIT_STOCK" in applied else "reserved"] >= p["quantity"],
              "STOCK_EFFECT_MISMATCH", "Stock totals cannot account for this reservation.")
    capture_expected = "CAPTURE_PAYMENT" in applied
    check(bool(payment) == capture_expected, "PAYMENT_RECEIPT_MISMATCH", "Payment existence differs from capture receipt.")
    if payment:
        check(payment["payment_id"] == str(uuid5(saga, "mock-payment")) and payment["state"] == "CAPTURED"
              and payment["version"] == 0 and payment["amount_minor"] == p["amount_minor"],
              "PAYMENT_STATE_MISMATCH", "Mock payment identity, amount, state or version differs.")
    check(len(ledger) == int(capture_expected) and (not ledger or (
        ledger[0]["type"] == "CAPTURE" and ledger[0]["amount_minor"] == p["amount_minor"]
        and ledger[0]["command_id"] == str(command_id(saga, "CAPTURE_PAYMENT"))
    )), "LEDGER_MISMATCH", "Unexpected or duplicate capture/refund ledger effect.")
    expected_results = {
        "CREATE_ORDER": {"order_id": p["order_id"], "state": "PENDING", "version": 0, "amount_minor": p["amount_minor"]},
        "CONFIRM_ORDER": {"order_id": p["order_id"], "state": "CONFIRMED", "version": 1},
        "RESERVE_STOCK": {"reservation_id": str(uuid5(saga, f"reservation:{p['sku']}")), "sku": p["sku"],
                          "quantity": p["quantity"], "state": "HELD", "version": 0},
        "COMMIT_STOCK": {"reservation_id": str(uuid5(saga, f"reservation:{p['sku']}")), "sku": p["sku"],
                         "quantity": p["quantity"], "state": "COMMITTED", "version": 1},
        "CAPTURE_PAYMENT": {"payment_id": str(uuid5(saga, "mock-payment")), "state": "CAPTURED",
                            "version": 0, "amount_minor": p["amount_minor"], "mode": "MOCK"},
    }
    for action in applied:
        result = receipts[action].get("receipt", {}).get("result") or {}
        check(all(result.get(k) == v for k, v in expected_results[action].items()),
              "RECEIPT_RESULT_MISMATCH", f"{action}: result differs from expected command effects.")
    return problems


def _action(command, service, mode="DOMAIN_WRITE"):
    return {"action": command.action, "service": service, "mode": mode,
            "command_id": str(command.id), "expected_version": command.expected_version,
            "payload": deepcopy(command.payload)}


def _read_action(action, service="control", **details):
    return {"action": action, "service": service, "mode": "READ_ONLY", **details}


def _comp_action(saga, action, service, version, payload):
    return {"action": action, "service": service, "mode": "DOMAIN_WRITE",
            "command_id": str(command_id(saga, action)), "expected_version": version, "payload": deepcopy(payload)}


def _forward_effect(facts, action, saga, p):
    quantity = p["quantity"]
    stock = facts["stock"]
    if action == "CREATE_ORDER":
        if facts.get("order") or not facts.get("product") or not facts["product"]["active"]:
            raise SimulationRejected("Order already exists or catalogue SKU is inactive/unavailable.")
        facts["order"] = {"order_id": p["order_id"], "customer_id": p["customer_id"],
                          "amount_minor": p["amount_minor"], "state": "PENDING", "version": 0}
        facts["items"] = [{"sku": p["sku"], "qty": quantity, "unit_price_minor": p["unit_price_minor"]}]
    elif action == "RESERVE_STOCK":
        if facts["reservations"] or stock["available"] < quantity:
            raise SimulationRejected("Insufficient stock or an existing reservation.")
        stock["available"] -= quantity
        stock["reserved"] += quantity
        stock["version"] += 1
        facts["reservations"] = [{"reservation_id": str(uuid5(saga, f"reservation:{p['sku']}")),
                                  "sku": p["sku"], "qty": quantity, "state": "HELD", "version": 0}]
    elif action == "CAPTURE_PAYMENT":
        if facts.get("payment") or facts["ledger"]:
            raise SimulationRejected("Payment effect already exists; blind capture would duplicate it.")
        facts["payment"] = {"payment_id": str(uuid5(saga, "mock-payment")),
                            "amount_minor": p["amount_minor"], "state": "CAPTURED", "version": 0}
        facts["ledger"] = [{"type": "CAPTURE", "amount_minor": p["amount_minor"],
                            "command_id": str(command_id(saga, action))}]
    elif action == "CONFIRM_ORDER":
        if facts["order"]["state"] != "PENDING" or facts["order"]["version"] != 0:
            raise SimulationRejected("Order confirmation version or state conflict.")
        facts["order"].update(state="CONFIRMED", version=1)
    elif action == "COMMIT_STOCK":
        reservation = facts["reservations"][0]
        if reservation["state"] != "HELD" or reservation["version"] != 0 or stock["reserved"] < quantity:
            raise SimulationRejected("Reservation cannot be committed.")
        stock["reserved"] -= quantity
        stock["sold"] += quantity
        stock["version"] += 1
        reservation.update(state="COMMITTED", version=1)


def _projected(facts, target, checks, captured, refunded):
    return {"projected_state": target, "verification": "PROJECTED_PASS" if all(checks.values()) else "PROJECTED_FAIL",
            "checks": checks, "violated_invariants": [name for name, passed in checks.items() if not passed],
            "order_state": facts["order"]["state"] if facts.get("order") else None,
            "reservation_state": facts["reservations"][0]["state"] if facts.get("reservations") else None,
            "stock": {key: facts["stock"][key] for key in ("available", "reserved", "sold", "initial_total")}
            if facts.get("stock") else None,
            "payment_state": facts["payment"]["state"] if facts.get("payment") else None,
            "captured_minor": captured, "refunded_minor": refunded, "net_payment_minor": captured-refunded,
            "note": "Predicted copied-state outcome only; no live effect or terminal transition."}


def _completed(facts, frozen, receipts_ok):
    checked = evaluate(frozen, facts, receipts_ok=receipts_ok, steps_ok=receipts_ok)
    return _projected(facts, "COMPLETED", checked["checks"],
                      checked["captured_minor"], checked["refunded_minor"])


def _compensated(facts, p, receipts_ok):
    stock, order = facts["stock"], facts["order"]
    counts = [stock[k] for k in ("available", "reserved", "sold")]
    ledger = facts["ledger"]
    captures = [r for r in ledger if r["type"] == "CAPTURE"]
    refunds = [r for r in ledger if r["type"] == "REFUND"]
    captured = sum(row["amount_minor"] for row in captures)
    refunded = sum(row["amount_minor"] for row in refunds)
    checks = {
        "INV-01": min(counts) >= 0 and sum(counts) == stock["initial_total"],
        "INV-03": order["state"] == "CANCELLED" and all(r["state"] in ("RELEASED", "RESTOCKED") for r in facts["reservations"])
                  and captured == refunded and (facts["payment"] is None or facts["payment"]["state"] == "REFUNDED"),
        "INV-04": len(captures) == len(refunds) and len(captures) <= 1
                  and (not captures or captured == p["amount_minor"]),
        "INV-05": receipts_ok,
    }
    return _projected(facts, "COMPENSATED", checks, captured, refunded)


def objective(plan_type, actions, policy, historical):
    weights = policy.get("plan_weights", PLAN_WEIGHTS)
    if set(weights) != set(PLAN_WEIGHTS) or not all(isfinite(v) and 0 <= v <= 1 for v in weights.values()) or abs(sum(weights.values()) - 1) > 1e-8:
        raise SimulationRejected("Invalid active plan-scoring weights.")
    latency = 0
    failure_sum = 0.0
    estimates = []
    for action in actions:
        name = action["action"]
        observed = historical.get(name)
        if observed and observed["samples"] >= 5 and observed["successes"] >= 3 and observed["avg_success_ms"] is not None:
            duration = max(1, round(observed["avg_success_ms"]))
            failure = 1 - observed["successes"] / observed["samples"]
            source = "observed_finished_attempts"
        else:
            duration, failure = (250, 0.20) if action["mode"] == "DOMAIN_WRITE" else (120, 0.10)
            source = "conservative_demo_default"
        latency += duration
        failure_sum += failure
        estimates.append({"action": name, "estimated_ms": duration, "failure_estimate": failure,
                          "source": source, "observed_samples": observed["samples"] if observed else 0})
    if plan_type == "WAIT_AND_RECHECK":
        latency += 1000   # minimum bounded recheck delay
    cost, disruption = ESTIMATE_DEFAULTS[plan_type]
    factors = {"time": min(latency / policy["sla_ms"], 1.0), "cost": cost, "disruption": disruption,
               "failure": min(failure_sum, 1.0)}
    score = round(sum(weights[key] * factors[key] for key in PLAN_WEIGHTS), 6)
    return {"score": score, "factors": factors, "weights": weights, "estimated_ms": latency,
            "contributions": {key: round(weights[key] * factors[key], 6) for key in PLAN_WEIGHTS},
            "action_estimates": estimates,
            "data_sufficiency": "observed" if estimates and all(e["source"] == "observed_finished_attempts" for e in estimates) else "mixed_or_default",
            "estimation_note": "Latency estimates use observed attempts when sufficient; cost/disruption are documented demo defaults. Failure uses a conservative bounded sum, not calibrated probability."}


def compare(snapshot: dict, historical: dict | None = None) -> dict:
    h = historical or {}
    evidence = inspect_snapshot(snapshot)
    p, policy, facts, applied = (evidence[k] for k in ("frozen", "policy", "facts", "applied"))
    saga = evidence["saga_id"]
    common = list(evidence["issues"])
    mutable = list(common)
    if evidence["saga"]["deadline_expired"]:
        mutable.append(_problem("DEADLINE_EXPIRED", "Recovery deadline expired; manual review is required."))
    reconciliation = [_read_action("RECONCILE_RECEIPT", service, step=cmd.action, command_id=str(cmd.id))
                      for service, cmd in evidence["commands"] if cmd.action in applied and
                      evidence["states"].get(cmd.action, {}).get("state") != "SUCCEEDED"]
    candidates = []

    # Resume: replay only a missing, known-not-applied command in DAG order.
    resume_reasons = list(mutable)
    missing = [(name, cmd) for name, cmd in evidence["commands"] if cmd.action not in applied]
    max_attempts = min(3, int(policy.get("max_retries", 3)))
    if not missing:
        resume_reasons.append(_problem("NO_FORWARD_EFFECTS_NEEDED", "All forward effects exist; use reconciliation-only."))
    for name, cmd in missing:
        step = evidence["states"].get(cmd.action, {})
        if step.get("state") == "FAILED":
            resume_reasons.append(_problem("NON_RETRYABLE_STEP", f"{cmd.action}: known permanent rejection."))
        if step.get("attempt_count", 0) >= max_attempts:
            resume_reasons.append(_problem("RETRY_LIMIT_EXHAUSTED", f"{cmd.action}: bounded retry limit reached."))
    if not resume_reasons:
        copied = deepcopy(facts)
        actions = list(reconciliation)
        try:
            for service, cmd in missing:
                _forward_effect(copied, cmd.action, saga, p)
                actions.append(_action(cmd, service))
            actions.append(_read_action("VERIFY_CHECKOUT"))
            result = _completed(copied, p, receipts_ok=True)
            if result["verification"] != "PROJECTED_PASS":
                resume_reasons.append(_problem("SIMULATION_INVARIANT_FAILED", "Forward projection violates a semantic invariant."))
            candidates.append(_candidate("RESUME_FORWARD", resume_reasons, actions, result,
                                         objective("RESUME_FORWARD", actions, policy, h) if not resume_reasons else None))
        except (SimulationRejected, KeyError, IndexError, TypeError) as exc:
            candidates.append(_candidate("RESUME_FORWARD", [_problem("FORWARD_PRECONDITION_FAILED", str(exc))]))
    else:
        candidates.append(_candidate("RESUME_FORWARD", resume_reasons))

    # Compensation is a new simulated action sequence, never a rollback of remote commits.
    comp_reasons = list(mutable)
    if not policy.get("allow_compensation", False):
        comp_reasons.append(_problem("POLICY_PROHIBITS_COMPENSATION", "Active policy does not allow compensation."))
    if not facts.get("order"):
        comp_reasons.append(_problem("ORDER_NOT_CREATED", "No order exists to cancel; a compensated terminal state cannot be proven."))
    if not comp_reasons:
        copied = deepcopy(facts)
        actions = list(reconciliation)
        qty = p["quantity"]
        reservation = copied["reservations"][0] if copied["reservations"] else None
        # Demo workflow has no shipping/fulfillment stage: committed reservations
        # are unfulfilled only within this restricted academic domain.
        if reservation and reservation["state"] == "COMMITTED":
            actions.append(_comp_action(saga, "RESTOCK_STOCK", "inventory", reservation["version"],
                                        {"sku": p["sku"], "quantity": qty, "reservation_id": reservation["reservation_id"]}))
            copied["stock"]["sold"] -= qty
            copied["stock"]["available"] += qty
            copied["stock"]["version"] += 1
            reservation.update(state="RESTOCKED", version=reservation["version"]+1)
        def cancel_order():
            order = copied["order"]
            actions.append(_comp_action(saga, "CANCEL_ORDER", "order", order["version"], {"order_id": p["order_id"]}))
            order.update(state="CANCELLED", version=order["version"]+1)
        if copied["order"]["state"] == "CONFIRMED":
            cancel_order()
        if copied["payment"]:
            pay = copied["payment"]
            actions.append(_comp_action(saga, "REFUND_PAYMENT", "payment", pay["version"],
                                        {"payment_id": pay["payment_id"], "amount_minor": p["amount_minor"]}))
            copied["ledger"].append({"type": "REFUND", "amount_minor": p["amount_minor"],
                                     "command_id": str(command_id(saga, "REFUND_PAYMENT"))})
            pay.update(state="REFUNDED", version=pay["version"]+1)
        if reservation and reservation["state"] == "HELD":
            actions.append(_comp_action(saga, "RELEASE_STOCK", "inventory", reservation["version"],
                                        {"sku": p["sku"], "quantity": qty, "reservation_id": reservation["reservation_id"]}))
            copied["stock"]["reserved"] -= qty
            copied["stock"]["available"] += qty
            copied["stock"]["version"] += 1
            reservation.update(state="RELEASED", version=reservation["version"]+1)
        if copied["order"]["state"] == "PENDING":
            cancel_order()
        actions.append(_read_action("VERIFY_COMPENSATION"))
        result = _compensated(copied, p, receipts_ok=True)
        if result["verification"] != "PROJECTED_PASS":
            comp_reasons.append(_problem("SIMULATION_INVARIANT_FAILED", "Compensation projection violates a semantic invariant."))
        candidates.append(_candidate("COMPENSATE", comp_reasons, actions, result,
                                     objective("COMPENSATE", actions, policy, h) if not comp_reasons else None))
    else:
        candidates.append(_candidate("COMPENSATE", comp_reasons))

    reconcile_reasons = list(common)
    if missing:
        reconcile_reasons.append(_problem("FORWARD_EFFECTS_MISSING", "Read-only reconciliation cannot complete missing effects."))
    if not reconcile_reasons:
        result = _completed(deepcopy(facts), p, receipts_ok=True)
        if result["verification"] == "PROJECTED_PASS":
            actions = reconciliation + [_read_action("VERIFY_CHECKOUT")]
            candidates.append(_candidate("RECONCILE_ONLY", actions=actions, result=result,
                                         components=objective("RECONCILE_ONLY", actions, policy, h)))
        else:
            candidates.append(_candidate("RECONCILE_ONLY", [_problem("INVARIANT_FAILED", "Known data is not a consistent terminal state.")], result=result))
    else:
        candidates.append(_candidate("RECONCILE_ONLY", reconcile_reasons))

    terminal = [c for c in candidates if c["status"] == "ELIGIBLE"]
    wait_reasons = []
    if terminal:
        wait_reasons.append(_problem("SAFE_TERMINAL_PLAN_AVAILABLE", "There is an eligible terminal projection."))
    if not any(issue["temporary"] for issue in common):
        wait_reasons.append(_problem("NO_TRANSIENT_UNCERTAINTY", "No transient uncertainty justifies another wait."))
    if evidence["saga"]["deadline_expired"] or any(job.get("rechecks", 0) > 3 for job in evidence["jobs"]):
        wait_reasons.append(_problem("RECHECK_LIMIT_OR_DEADLINE", "Bounded rechecks or deadline exhausted."))
    if any(not issue["temporary"] for issue in common):
        wait_reasons.append(_problem("KNOWN_CONFLICT", "Known invariant or workflow conflict requires review."))
    wait_actions = [_read_action("WAIT_AND_RECHECK")]
    candidates.append(_candidate("WAIT_AND_RECHECK", wait_reasons, wait_actions,
        {"projected_state": "WAITING", "verification": "NOT_TERMINAL"},
        objective("WAIT_AND_RECHECK", wait_actions, policy, h) if not wait_reasons else None))
    manual_reasons = [_problem("SAFE_ALTERNATIVE_AVAILABLE", "A safe terminal projection or bounded recheck is available.")] if (
        terminal or not wait_reasons) else []
    manual_actions = [_read_action("REQUEST_MANUAL_REVIEW")]
    candidates.append(_candidate("MANUAL_REQUIRED", manual_reasons, manual_actions,
        {"projected_state": "MANUAL_REQUIRED", "verification": "NOT_TERMINAL"},
        objective("MANUAL_REQUIRED", manual_actions, policy, h) if not manual_reasons else None))
    eligible = [c for c in candidates if c["status"] == "ELIGIBLE"]
    selected = min(eligible, key=lambda c: (c["score"], c["components"]["factors"]["disruption"], c["plan_type"]))
    reason = ("Lowest objective among safety-gated terminal projections." if selected["plan_type"] in TERMINAL_PLANS
              else "No safe terminal projection; bounded wait or manual review is required.")
    return {"selected_plan_type": selected["plan_type"], "recommendation_reason": reason,
            "candidates": candidates, "gate_issues": common,
            "selection_note": "Advisory simulation only. No execution permission or real terminal state."}
