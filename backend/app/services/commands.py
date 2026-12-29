"""Stable command identities and local atomic effect/receipt/outbox execution."""
import hashlib
import json
from dataclasses import dataclass
from uuid import UUID, uuid5, NAMESPACE_URL
from sqlalchemy import text
from sqlalchemy.engine import Engine, Connection


class DomainRejected(Exception):
    """The action was rejected and its local transaction rolls back."""
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def stable_hash(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def command_id(saga_id: UUID, action: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"dataafterlife:{saga_id}:{action}")


@dataclass(frozen=True)
class Command:
    saga_id: UUID
    action: str
    payload: dict
    expected_version: int | None = None

    @property
    def id(self) -> UUID:
        return command_id(self.saga_id, self.action)

    @property
    def request_hash(self) -> str:
        return stable_hash({"saga_id": str(self.saga_id), "action": self.action,
                            "payload": self.payload, "expected_version": self.expected_version})


class Service:
    name: str
    actions: tuple[str, ...]

    def __init__(self, engine: Engine):
        self.engine = engine

    @staticmethod
    def _lock_saga(conn: Connection, saga_id: UUID) -> None:
        key = int.from_bytes(uuid5(saga_id, "service-fence").bytes[:8], "big", signed=True)
        conn.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": key})

    @staticmethod
    def _current_fence(conn: Connection, saga_id: UUID) -> int | None:
        return conn.execute(text("SELECT token FROM saga_fences WHERE saga_id=:saga"),
                            {"saga": saga_id}).scalar_one_or_none()

    def advance_fence(self, saga_id: UUID, token: int) -> None:
        """Install a monotonic local fence, serialized with all same-saga effects."""
        if token <= 0:
            raise DomainRejected("INVALID_FENCE")
        with self.engine.begin() as conn:
            self._lock_saga(conn, saga_id)
            current = self._current_fence(conn, saga_id)
            if current is not None and current > token:
                raise DomainRejected("STALE_FENCE")
            conn.execute(text(
                "INSERT INTO saga_fences (saga_id,token) VALUES (:saga,:token) "
                "ON CONFLICT (saga_id) DO UPDATE SET token=EXCLUDED.token,updated_at=now() "
                "WHERE saga_fences.token <= EXCLUDED.token"
            ), {"saga": saga_id, "token": token})

    def execute(self, command: Command, fencing_token: int | None = None) -> dict:
        if command.action not in self.actions:
            raise DomainRejected("UNSUPPORTED_ACTION")
        if command.action in ("CANCEL_ORDER", "RELEASE_STOCK", "RESTOCK_STOCK", "REFUND_PAYMENT") and fencing_token is None:
            raise DomainRejected("FENCE_REQUIRED")
        # Serialize concurrent replays of one command ID in this database only.
        lock_id = int.from_bytes(command.id.bytes[:8], byteorder="big", signed=True)
        with self.engine.begin() as conn:
            self._lock_saga(conn, command.saga_id)
            if fencing_token is not None and self._current_fence(conn, command.saga_id) != fencing_token:
                raise DomainRejected("STALE_FENCE")
            conn.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": lock_id})
            receipt = conn.execute(text(
                "SELECT saga_id,action,request_hash,result_json FROM command_receipts WHERE command_id=:id"
            ), {"id": command.id}).mappings().one_or_none()
            if receipt is not None:
                if (receipt["saga_id"], receipt["action"], receipt["request_hash"]) != (
                        command.saga_id, command.action, command.request_hash):
                    raise DomainRejected("COMMAND_PAYLOAD_CONFLICT")
                return {"status": "ALREADY_APPLIED", "receipt": receipt["result_json"]}

            # Prior-phase/internal callers may replay a receipt read-only, but a
            # registered saga's new effects require its current worker token.
            if fencing_token is None and self._current_fence(conn, command.saga_id) is not None:
                raise DomainRejected("FENCE_REQUIRED")
            effect = self.apply(conn, command)
            event_id = uuid5(command.id, "outbox")
            envelope = {"command_id": str(command.id), "saga_id": str(command.saga_id),
                        "service": self.name, "action": command.action, "event_id": str(event_id),
                        "result": effect}
            conn.execute(text(
                "INSERT INTO command_receipts (command_id,saga_id,action,request_hash,result_json) "
                "VALUES (:id,:saga,:action,:hash,CAST(:result AS jsonb))"
            ), {"id": command.id, "saga": command.saga_id, "action": command.action,
                "hash": command.request_hash, "result": json.dumps(envelope)})
            conn.execute(text(
                "INSERT INTO outbox (event_id,command_id,saga_id,event_type,payload) "
                "VALUES (:event,:id,:saga,:action,CAST(:payload AS jsonb))"
            ), {"event": event_id, "id": command.id, "saga": command.saga_id,
                "action": command.action, "payload": json.dumps(envelope)})
        return {"status": "APPLIED", "receipt": envelope}

    def apply(self, conn: Connection, command: Command) -> dict:
        raise NotImplementedError

    def get_receipt(self, command: Command) -> dict | None:
        """None means an authoritative read found no receipt, not permission to retry."""
        with self.engine.connect() as conn:
            row = conn.execute(text(
                "SELECT saga_id,action,request_hash,result_json FROM command_receipts WHERE command_id=:id"
            ), {"id": command.id}).mappings().one_or_none()
            if row is None:
                return None
            if (row["saga_id"], row["action"], row["request_hash"]) != (
                    command.saga_id, command.action, command.request_hash):
                raise DomainRejected("COMMAND_PAYLOAD_CONFLICT")
            return row["result_json"]

    def reconcile_receipt(self, command: Command, fencing_token: int) -> dict | None:
        """Fenced, synchronized authoritative read; waits for in-flight same-saga effects."""
        with self.engine.begin() as conn:
            self._lock_saga(conn, command.saga_id)
            if self._current_fence(conn, command.saga_id) != fencing_token:
                raise DomainRejected("STALE_FENCE")
            row = conn.execute(text(
                "SELECT saga_id,action,request_hash,result_json FROM command_receipts WHERE command_id=:id"
            ), {"id": command.id}).mappings().one_or_none()
            if row is None:
                return None
            if (row["saga_id"], row["action"], row["request_hash"]) != (
                    command.saga_id, command.action, command.request_hash):
                raise DomainRejected("COMMAND_PAYLOAD_CONFLICT")
            return row["result_json"]
