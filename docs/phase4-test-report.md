# Phase 4 test report

Date: 22 December 2026. Version 0.4.0. The user confirmed Phase 3 acceptance.

## Scope

Checkout graph validation and topological ordering, downstream blast radius, linked
business record references, SRS risk formula, explainable evidence and version history,
and risk-aware eligible-job ordering with a 30-second starvation safeguard.
Control DB migration control_0003, business stores retain their 0002 heads.

## Observed verification

| Check | Result |
|---|---|
| Offline tests | **67 passed**, 20 real-store tests skipped (2.59 seconds) |
| Python compilation | Pass |
| Generated OpenAPI | Pass; graph, assessment history, tier filter and policy routes present |
| Hand-calculated SRS example | 77.50 / HIGH; contributions 25 + 14 + 25 + 6 + 7.5 |
| Real PostgreSQL acceptance | Pending user execution |

The hand-calculated example is a **unit test fixture**, not an actual operational incident metric.

New real-store tests exercise:

- Two controlled confirmation failures with durable, distinct assessment history, graph
  affected nodes, tier-filtered API, and eventual verified completion.
- Policy activation with immutable old version, audit record and expected-version conflict;
  the test rolls back its policy change to preserve the user's configuration.
- Scoped real job claiming based on actual persisted risk, then aging priority for an older due job.

Run from normal PowerShell (stop API and worker first):

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
```

Expected: **87 passing tests** and four ready stores. This is the pending acceptance target.
Phase 5 should start only after the user's real PostgreSQL run passes.

## Decisions and limitations

- Fixed impact classifications: routine 0, delayed 0.5, payment possibly applied or verifier 1.
  Weights, amount threshold and SLA are versioned. Policy update does not rewrite previous risk
  history; the next incident reassessment uses the current policy.
- Unknown receipt/read is prioritized conservatively. Invariant and lease safety are unchanged.
- Priority is based on latest persisted assessment for **due** jobs; aged jobs receive FIFO priority
  after 30 seconds. This is not a calibrated ML prediction or authorization to execute compensation.
- Existing resolved incidents without Phase 4 assessment history are left unscored.
  Open unscored incidents are assessed during seeding from current persisted evidence, not backdated.
- Planner/simulator, compensation, and ML remain future phases.

**Acceptance update:** The user subsequently confirmed completion; no exact terminal transcript was supplied. Phase 5 began on that confirmation.
