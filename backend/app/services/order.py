from sqlalchemy import text
from uuid import UUID, uuid5
from app.services.commands import Command, DomainRejected, Service


class OrderService(Service):
    name = "order"
    actions = ("CREATE_ORDER", "CONFIRM_ORDER", "CANCEL_ORDER")

    def apply(self, conn, command: Command) -> dict:
        p = command.payload
        order_id = UUID(p["order_id"])
        if command.action == "CREATE_ORDER":
            if p["quantity"] <= 0 or p["unit_price_minor"] < 0 or (
                    p["amount_minor"] != p["quantity"] * p["unit_price_minor"]):
                raise DomainRejected("INVALID_ORDER_AMOUNT")
            conn.execute(text(
                "INSERT INTO orders (order_id,saga_id,customer_id,amount_minor,state) "
                "VALUES (:id,:saga,:customer,:amount,'PENDING')"
            ), {"id": order_id, "saga": command.saga_id, "customer": p["customer_id"],
                "amount": p["amount_minor"]})
            conn.execute(text(
                "INSERT INTO order_items (item_id,order_id,sku,qty,unit_price_minor) "
                "VALUES (:item,:id,:sku,:qty,:price)"
            ), {"item": uuid5(order_id, p["sku"]), "id": order_id, "sku": p["sku"],
                "qty": p["quantity"], "price": p["unit_price_minor"]})
            return {"order_id": str(order_id), "state": "PENDING", "version": 0,
                    "amount_minor": p["amount_minor"]}
        if command.action == "CANCEL_ORDER":
            expected_state = {0: "PENDING", 1: "CONFIRMED"}.get(command.expected_version)
            if expected_state is None:
                raise DomainRejected("ORDER_STATE_CONFLICT")
            row = conn.execute(text(
                "UPDATE orders SET state='CANCELLED',version=version+1,updated_at=now() "
                "WHERE saga_id=:saga AND order_id=:id AND state=:previous AND version=:version RETURNING version"
            ), {"saga": command.saga_id, "id": order_id, "previous": expected_state,
                "version": command.expected_version}).one_or_none()
            if row is None:
                raise DomainRejected("ORDER_STATE_CONFLICT")
            return {"order_id": str(order_id), "state": "CANCELLED", "version": row.version}
        row = conn.execute(text(
            "UPDATE orders SET state='CONFIRMED',version=version+1,updated_at=now() "
            "WHERE saga_id=:saga AND order_id=:id AND state='PENDING' AND version=:version "
            "RETURNING version"
        ), {"saga": command.saga_id, "id": order_id, "version": command.expected_version}).one_or_none()
        if row is None:
            raise DomainRejected("ORDER_STATE_CONFLICT")
        return {"order_id": str(order_id), "state": "CONFIRMED", "version": row.version}
