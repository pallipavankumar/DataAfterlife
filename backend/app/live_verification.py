"""Reconstruct approved effects independently of the action journal.

Compare real receipts/outbox and versioned entity facts against a valid prefix of
the approved plan. No copying of projected PASS into the authoritative verifier.
"""
from copy import deepcopy
from uuid import UUID
from app.services.commands import Command
from app.coordinator import workflow_commands
from app.snapshot import read_service, json_copy
from app.planner import _forward_effect, _completed, _compensated
from app.services.commands import DomainRejected


def domain_commands(saga, actions):
    result = []
    for a in actions:
        if a["mode"] != "DOMAIN_WRITE":
            continue
        c = Command(saga, a["action"], a["payload"], a["expected_version"])
        if str(c.id) != a["command_id"]:
            raise DomainRejected("COMMAND_ID_MISMATCH")
        result.append((a["service"], c))
    return result


def facts_for(stores):
    facts = {k: deepcopy(v) for store in stores.values() for k, v in store["facts"].items()}
    # Ledger row IDs are internal identities: command ID and amount/type are
    # checked, including exact multiplicity. Order the ledger semantically.
    facts["ledger"] = sorted([{k: r[k] for k in ("type", "command_id", "amount_minor")}
                               for r in facts["ledger"]], key=lambda r: r["type"])
    return facts


def transition(facts, saga, command, frozen):
    action = command.action
    qty = frozen["quantity"]
    if action in ("CREATE_ORDER","RESERVE_STOCK","CAPTURE_PAYMENT","CONFIRM_ORDER","COMMIT_STOCK"):
        _forward_effect(facts, action, saga, frozen)
    elif action == "CANCEL_ORDER":
        facts["order"].update(state="CANCELLED", version=command.expected_version+1)
    elif action == "REFUND_PAYMENT":
        facts["payment"].update(state="REFUNDED", version=command.expected_version+1)
        facts["ledger"].append({"type": "REFUND", "amount_minor": frozen["amount_minor"], "command_id": str(command.id)})
    elif action in ("RELEASE_STOCK","RESTOCK_STOCK"):
        release = action == "RELEASE_STOCK"
        stock = facts["stock"]
        stock["reserved" if release else "sold"] -= qty
        stock["available"] += qty
        stock["version"] += 1
        facts["reservations"][0].update(state="RELEASED" if release else "RESTOCKED", version=command.expected_version+1)
    else:
        raise DomainRejected("UNSUPPORTED_ACTION")
    if action in ("CREATE_ORDER","CONFIRM_ORDER","CANCEL_ORDER"):
        keys = ["order_id","state","version"] + (["amount_minor"] if action == "CREATE_ORDER" else [])
        return {k: facts["order"][k] for k in keys}
    if action in ("CAPTURE_PAYMENT","REFUND_PAYMENT"):
        return {**facts["payment"], "mode": "MOCK"}
    r = facts["reservations"][0]
    return {"reservation_id": r["reservation_id"], "sku": r["sku"], "quantity": r["qty"],
            "state": r["state"], "version": r["version"]}


def check_progress(original, current, saga, actions, journal, frozen):
    """Known facts must match a receipt-proven prefix; extra effects fail closed."""
    old = {a:r for st in original.values() for a,r in st["receipts"].items()}
    new = {a:r for st in current.values() for a,r in st["receipts"].items()}
    if any(st["unexpected_command_ids"] for st in current.values()):
        raise DomainRejected("UNEXPECTED_COMMANDS")
    expected = facts_for(original)
    already = {a for a,r in old.items() if r["status"] == "APPLIED"}
    for action in already:
        if new.get(action) != old[action]:
            raise DomainRejected("RECEIPT_CHANGED")
    permitted = domain_commands(saga, actions)
    names = {c.action for _,c in permitted}
    if any(r["status"] not in ("APPLIED","NOT_FOUND") for r in new.values()):
        raise DomainRejected("RECEIPT_CONFLICT")
    if any(r["status"] == "APPLIED" and a not in names|already for a,r in new.items()):
        raise DomainRejected("UNEXPECTED_COMMANDS")
    seen_missing = False
    observed = set()
    for _, command in permitted:
        receipt = new[command.action]
        state = journal.get(command.action, "PENDING")
        if receipt["status"] == "NOT_FOUND":
            seen_missing = True
            if state == "SUCCEEDED":
                raise DomainRejected("ACKNOWLEDGED_EFFECT_MISSING")
            continue
        if seen_missing or state == "PENDING":
            raise DomainRejected("UNAUTHORIZED_OR_OUT_OF_ORDER_EFFECT")
        result = transition(expected, saga, command, frozen)
        if receipt["receipt"]["result"] != result:
            raise DomainRejected("RECEIPT_RESULT_MISMATCH")
        observed.add(command.action)
    actual = facts_for(current)
    # Strict stock version check: unrelated SKU activity invalidates the plan
    # rather than assuming it is safe. No global snapshot/transaction claim.
    if actual != expected:
        raise DomainRejected("BUSINESS_FACTS_CHANGED")
    return actual, observed


def read_progress(engines, saga, frozen, original, actions, journal, token):
    forward = workflow_commands(saga, frozen)
    by_id = {c.id:(service,c) for service,c in forward}
    for service,c in domain_commands(saga, actions):
        by_id[c.id] = (service,c)
    commands = list(by_id.values())
    current = {}
    for name in ("order","inventory","payment"):
        current[name] = json_copy(read_service(engines[name], name, saga, frozen, commands))
        if current[name]["fence"] != {"token":token}:
            raise DomainRejected("STALE_FENCE")
    return check_progress(original, current, saga, actions, journal, frozen)


def terminal_result(facts, frozen, compensation, all_known):
    projected = _compensated(facts, frozen, all_known) if compensation else _completed(facts, frozen, all_known)
    # Recompute based on live, freshly read facts, not saved simulation results.
    checks = projected["checks"]
    return {"result": "PASS" if all(checks.values()) else "FAIL", "checks": checks,
            "captured_minor": projected["captured_minor"], "refunded_minor": projected["refunded_minor"],
            "net_payment_minor": projected["net_payment_minor"], "target": projected["projected_state"]}
