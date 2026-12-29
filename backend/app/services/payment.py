"""Mock payment only. There is no gateway, funding account or external charge."""
from sqlalchemy import text
from uuid import uuid5
from app.services.commands import Command, DomainRejected, Service, command_id


class PaymentService(Service):
    name = "payment"
    actions = ("CAPTURE_PAYMENT", "REFUND_PAYMENT")

    def apply(self, conn, command: Command) -> dict:
        amount = command.payload["amount_minor"]
        if not isinstance(amount, int) or amount < 0:
            raise DomainRejected("INVALID_PAYMENT_AMOUNT")
        payment_id = uuid5(command.saga_id, "mock-payment")
        params = {"id": payment_id, "saga": command.saga_id, "amount": amount,
                  "entry": uuid5(command.id, "ledger"), "command": command.id}
        if command.action == "REFUND_PAYMENT":
            if command.payload.get("payment_id") != str(payment_id) or command.expected_version != 0:
                raise DomainRejected("PAYMENT_STATE_CONFLICT")
            row = conn.execute(text(
                "UPDATE payments SET state='REFUNDED',version=version+1,updated_at=now() "
                "WHERE payment_id=:id AND saga_id=:saga AND state='CAPTURED' AND version=0 AND amount_minor=:amount RETURNING version"
            ), params).one_or_none()
            if row is None:
                raise DomainRejected("PAYMENT_STATE_CONFLICT")
            ledger = conn.execute(text("SELECT type,amount_minor,command_id FROM ledger WHERE payment_id=:id"), params).mappings().all()
            if len(ledger) != 1 or dict(ledger[0]) != {"type": "CAPTURE", "amount_minor": amount, "command_id": command_id(command.saga_id, "CAPTURE_PAYMENT")}:
                raise DomainRejected("LEDGER_CONFLICT")
            conn.execute(text(
                "INSERT INTO ledger (entry_id,payment_id,command_id,type,amount_minor) VALUES (:entry,:id,:command,'REFUND',:amount)"
            ), params)
            return {"payment_id": str(payment_id), "state": "REFUNDED", "version": row.version,
                    "amount_minor": amount, "mode": "MOCK"}
        conn.execute(text(
            "INSERT INTO payments (payment_id,saga_id,amount_minor,state) "
            "VALUES (:id,:saga,:amount,'CAPTURED')"
        ), params)
        conn.execute(text(
            "INSERT INTO ledger (entry_id,payment_id,command_id,type,amount_minor) "
            "VALUES (:entry,:id,:command,'CAPTURE',:amount)"
        ), params)
        return {"payment_id": str(payment_id), "state": "CAPTURED", "version": 0,
                "amount_minor": amount, "mode": "MOCK"}
