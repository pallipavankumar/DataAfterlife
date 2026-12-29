# Phase 2 test report

Date: 22 December 2026. Version 0.2.0 — normal checkout workflow. **Acceptance confirmed by the user.**

Phase 1's actual PostgreSQL setup passed 18 tests (user-provided terminal output); all four
databases reported ready. See the preceding report for the exact measurements.

## Phase 2 verification executed here

| Check | Actual outcome |
|---|---|
| Offline unit/API suite | **31 passed**, 8 real-store tests skipped (1.56 s) |
| Python compile check | Pass |
| FastAPI OpenAPI generation | Pass; checkout, saga detail and timeline routes present |
| Real DB access from the assistant's restricted execution environment | Blocked (all four probes unreachable from this environment, despite the user's successful Docker run) |
| Phase 2 real PostgreSQL gate | Pending user execution |

New offline cases cover strict input validation, stable command identifiers, canonical request
hashes, changed-key conflict, replay without new effects, verifier PASS/FAIL, missing receipts,
inconsistent cross-store state, duplicate capture and unexpected extra reservations.

## Real PostgreSQL acceptance tests

The integration suite uses a unique test-only SKU for each test, plus explicit scoped cleanup
of the associated test records. It does not reinitialize the database or consume the seeded
demo product stock.

- Happy path and cross-store assertions: one order, reservation, capture, correct amount and
  stock, verified COMPLETED, five successful attempts, one outbox per receipt.
- Exact checkout duplicate and mismatched key: same saga and no extra effects; 409 on changed payload.
- Service command replay: original receipt, no new effects.
- Concurrent duplicate request and guarded start: only one saga and one execution.
- Concurrent reservation of the last unit: one completed, one insufficient-stock failure with no capture.
- Atomic rollback of a reservation after the effect but before the receipt/outbox: no partial effect.

Run in ordinary PowerShell, from the project:

```powershell
cd D:\IDB\backend
$env:DA_INTEGRATION = "1"
python -m pytest -q
Remove-Item Env:DA_INTEGRATION
```

The user confirmed the Phase 2 test run passed. No terminal transcript or elapsed timing was supplied,
so this report records the confirmation without inventing timing or exact executed-test metrics.
Phase 2 was not a durable worker:
an API crash after accepting a saga may leave it at its last persisted state. Recovery of that state,
leases/fencing, retry/backoff and fault lab are later phases.
