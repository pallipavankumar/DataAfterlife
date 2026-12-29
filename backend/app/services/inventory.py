from sqlalchemy import text
from uuid import uuid5
from app.services.commands import Command, DomainRejected, Service


class InventoryService(Service):
    name = "inventory"
    actions = ("RESERVE_STOCK", "COMMIT_STOCK", "RELEASE_STOCK", "RESTOCK_STOCK")

    def apply(self, conn, command: Command) -> dict:
        p = command.payload
        qty, sku = p["quantity"], p["sku"]
        if qty <= 0:
            raise DomainRejected("INVALID_QUANTITY")
        reservation_id = uuid5(command.saga_id, f"reservation:{sku}")
        params = {"id": reservation_id, "saga": command.saga_id, "sku": sku,
                  "qty": qty, "version": command.expected_version}
        if command.action in ("RELEASE_STOCK", "RESTOCK_STOCK"):
            release = command.action == "RELEASE_STOCK"
            if p.get("reservation_id") != str(reservation_id) or command.expected_version != (0 if release else 1):
                raise DomainRejected("RESERVATION_STATE_CONFLICT")
            previous, target, bucket = ("HELD", "RELEASED", "reserved") if release else ("COMMITTED", "RESTOCKED", "sold")
            row = conn.execute(text(
                "UPDATE reservations SET state=:target,version=version+1,updated_at=now() "
                "WHERE reservation_id=:id AND saga_id=:saga AND sku=:sku AND qty=:qty "
                "AND state=:previous AND version=:version RETURNING version"
            ), {**params, "target": target, "previous": previous}).one_or_none()
            if row is None:
                raise DomainRejected("RESERVATION_STATE_CONFLICT")
            stock = conn.execute(text(
                f"UPDATE stock SET {bucket}={bucket}-:qty,available=available+:qty,version=version+1,updated_at=now() "
                f"WHERE sku=:sku AND {bucket}>=:qty RETURNING version"
            ), params).one_or_none()
            if stock is None:
                raise DomainRejected("STOCK_STATE_CONFLICT")
            return {"reservation_id": str(reservation_id), "sku": sku, "quantity": qty,
                    "state": target, "version": row.version}
        if command.action == "RESERVE_STOCK":
            # The conditional UPDATE takes a row lock and rechecks availability
            # after competing writers commit. No separate check-then-update.
            stock = conn.execute(text(
                "UPDATE stock SET available=available-:qty,reserved=reserved+:qty,"
                "version=version+1,updated_at=now() WHERE sku=:sku AND available>=:qty "
                "RETURNING available,version"
            ), params).one_or_none()
            if stock is None:
                raise DomainRejected("INSUFFICIENT_STOCK")
            conn.execute(text(
                "INSERT INTO reservations (reservation_id,saga_id,sku,qty,state) "
                "VALUES (:id,:saga,:sku,:qty,'HELD')"
            ), params)
            return {"reservation_id": str(reservation_id), "sku": sku, "quantity": qty,
                    "state": "HELD", "version": 0}
        reservation = conn.execute(text(
            "UPDATE reservations SET state='COMMITTED',version=version+1,updated_at=now() "
            "WHERE reservation_id=:id AND saga_id=:saga AND sku=:sku AND qty=:qty "
            "AND state='HELD' AND version=:version RETURNING version"
        ), params).one_or_none()
        if reservation is None:
            raise DomainRejected("RESERVATION_STATE_CONFLICT")
        stock = conn.execute(text(
            "UPDATE stock SET reserved=reserved-:qty,sold=sold+:qty,version=version+1,updated_at=now() "
            "WHERE sku=:sku AND reserved>=:qty RETURNING version"
        ), params).one_or_none()
        if stock is None:
            raise DomainRejected("STOCK_STATE_CONFLICT")
        return {"reservation_id": str(reservation_id), "sku": sku, "quantity": qty,
                "state": "COMMITTED", "version": reservation.version}
