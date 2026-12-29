# Phase 6 test report — actual recovery and semantic verification

Version 0.6.0 | 22 December 2026.
Phase 5 accepted per the user's confirmation, without an exact terminal transcript.

## Observed checks

| Check | Result |
|---|---|
| Offline suite | 95 passed; 34 integration cases skipped (3.37 seconds) |
| New pure checks | 12 passed: receipt-proven execution prefix, partial refund, stale facts/receipt/ledger, valid forward, explicit fence, F6, endpoint auth and validation |
| Python compilation / generated OpenAPI | Passed |
| True PostgreSQL integration | Pending user execution; 129 tests expected |

Eleven new integration cases cover F6 actual verified compensation and idempotent
approval, F8 real process exit after refund commit and restart, approved forward
resume without recapture, stale stock before/after approval, competing plans, bounded
wait, committed-stock restock and reconcile-only, temporary release failure without
duplicate refund, and semantic anomaly after cancellation. The overall suite still
runs all earlier tests; real outcomes are not claimed until the acceptance run.

## Architecture and safety

- An admin accepts a fresh eligible candidate using its plan UUID and snapshot hash.
  The control transaction locks the job, incident and active policy, re-evaluates
  gates, persists a recovery run, and queues the same job (fence is never reset).
  Duplicate approval of the same plan is idempotent. Competing plans are rejected.
- Recovery actions have deterministic IDs for domain commands and durable intent,
  attempts and outcomes. Each business store applies compensation + receipt +
  outbox in one local transaction. Refund requires matching captured amount and
  capture ledger; release/restock requires the associated reservation state/version.
- Worker claim and takeover use existing leases/fences. The approved snapshot and
  action receipt prefix are checked before every new dispatch. Missing/unavailable
  evidence pauses or escalates. F8 consumes its crash flag durably before refund.
- The live verifier reconstructs the approved effect prefix against actual receipts
  and outbox, reads versioned facts twice under the lease, and checks the applicable
  INV-01 through INV-05 predicates. Only known PASS closes the incident and sets
  COMPLETED or COMPENSATED (INV-06). Wait/manual never becomes terminal success.
- Demo admin token gates execution; approval and finish evidence are audited. There
  is not yet a full operator login/RBAC system. The normal bounded forward worker
  still handles routine retries independently; explicit ranked-plan execution uses
  the approved-plan API. Automatic learning and dashboard arrive in later phases.
- Strict stock-version comparison is deliberately conservative: unrelated writes
  to the same SKU may require re-simulation or manual review. Partial compensation
  cannot fall back to the normal forward worker. No global distributed transaction,
  external fulfillment or real payment is supported. Expired or inconsistent
  partial recovery requires manual investigation, not arbitrary overrides.

## Acceptance

Stop the API and general worker; keep Docker Desktop open. Run:

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
```

Control DB head control_0005; business heads remain 0002. Expected **129 passed**.
Only begin Phase 7 after integration acceptance.

**Acceptance update:** The user confirmed completion; exact terminal transcript was not supplied. Phase 7 began on that confirmation.
