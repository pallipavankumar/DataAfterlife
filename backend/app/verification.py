"""Read-only verification of the normal checkout path (INV-01/02/04/05/06)."""
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from app.services.commands import DomainRejected


def evaluate(payload: dict, facts: dict, receipts_ok: bool, steps_ok: bool) -> dict:
    """Pure evaluator. Absent facts are known mismatches only after successful reads."""
    order = facts.get("order") or {}
    items = facts.get("items") or []
    reservations = facts.get("reservations") or []
    reservation = reservations[0] if len(reservations) == 1 else {}
    stock = facts.get("stock") or {}
    payment = facts.get("payment") or {}
    ledger = facts.get("ledger") or []
    expected = payload["amount_minor"]
    counts = [stock.get(key, -1) for key in ("available", "reserved", "sold")]
    stock_ok = all(isinstance(n, int) and n >= 0 for n in counts) and sum(counts) == stock.get("initial_total")
    captured = sum(row["amount_minor"] for row in ledger if row["type"] == "CAPTURE")
    refunded = sum(row["amount_minor"] for row in ledger if row["type"] == "REFUND")
    checks = {
        "INV-01": stock_ok,
        "INV-02": (
            str(order.get("order_id")) == payload["order_id"] and order.get("state") == "CONFIRMED"
            and order.get("customer_id") == payload["customer_id"] and order.get("amount_minor") == expected
            and len(items) == 1 and items[0]["sku"] == payload["sku"]
            and items[0]["qty"] == payload["quantity"] and items[0]["unit_price_minor"] == payload["unit_price_minor"]
            and len(reservations) == 1 and reservation.get("state") == "COMMITTED"
            and reservation.get("sku") == payload["sku"]
            and reservation.get("qty") == payload["quantity"]
            and payment.get("state") == "CAPTURED" and payment.get("amount_minor") == expected
            and captured - refunded == expected
        ),
        "INV-04": len(ledger) == 1 and ledger[0]["type"] == "CAPTURE" and refunded == 0 and captured == expected,
        "INV-05": receipts_ok and steps_ok,
    }
    passed = all(checks.values())
    return {"result": "PASS" if passed else "FAIL", "checks": checks,
            "captured_minor": captured, "refunded_minor": refunded}


def _row(conn, sql: str, params: dict):
    row = conn.execute(text(sql), params).mappings().one_or_none()
    return dict(row) if row is not None else None


def verify_checkout(engines, services, commands, saga_id, payload, steps_ok: bool) -> dict:
    """Each store is queried independently; outages never become PASS."""
    try:
        key = {"saga": saga_id, "order": payload["order_id"], "sku": payload["sku"]}
        with engines["order"].connect() as conn:
            order = _row(conn, "SELECT order_id,customer_id,state,amount_minor,version FROM orders WHERE saga_id=:saga", key)
            items = list(conn.execute(text(
                "SELECT sku,qty,unit_price_minor FROM order_items WHERE order_id=CAST(:order AS uuid)"
            ), key).mappings())
        with engines["inventory"].connect() as conn:
            reservations = list(conn.execute(text(
                "SELECT sku,qty,state,version FROM reservations WHERE saga_id=:saga"
            ), key).mappings())
            stock = _row(conn, "SELECT available,reserved,sold,initial_total FROM stock WHERE sku=:sku", key)
        with engines["payment"].connect() as conn:
            payment = _row(conn, "SELECT payment_id,amount_minor,state,version FROM payments WHERE saga_id=:saga", key)
            ledger = list(conn.execute(text(
                "SELECT l.type,l.amount_minor,l.command_id FROM ledger l JOIN payments p ON p.payment_id=l.payment_id "
                "WHERE p.saga_id=:saga"
            ), key).mappings())
        receipts_ok = True
        for service, command in commands:
            receipt = services[service].get_receipt(command)
            if not receipt or receipt.get("command_id") != str(command.id):
                receipts_ok = False
        expected_capture = next(cmd.id for _, cmd in commands if cmd.action == "CAPTURE_PAYMENT")
        receipts_ok = receipts_ok and len(ledger) == 1 and ledger[0]["command_id"] == expected_capture
        return evaluate(payload, {"order": order, "items": items, "reservations": reservations,
                                  "stock": stock, "payment": payment, "ledger": ledger},
                        receipts_ok, steps_ok)
    except (SQLAlchemyError, DomainRejected):
        return {"result": "UNKNOWN", "checks": {}, "reason": "AUTHORITATIVE_READ_UNAVAILABLE"}
