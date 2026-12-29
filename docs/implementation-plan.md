# DataAfterlife implementation roadmap

The supplied DataAfterlife Project Specification and SRS, section 14 and final AI brief,
governs this sequence. Stop at every acceptance gate; no fabricated recovery data.

| Phase | Deliverable | Exit condition |
|---|---|---|
| 1 — Foundation | Four DB instances, local ports/volumes, schemas, health, safe seed/reset | **Passed:** 18 real and offline tests |
| 2 — Business workflows | Atomic local order, inventory and simulated-payment commands; receipts/outbox; idempotent API | **Passed per user's test confirmation** |
| 3 — Durability & failure | Durable jobs and attempts, lease/fencing, fault injection, restart, unknown receipt reconciliation | **Passed per user's test confirmation** |
| 4 — Dependency & risk | Checkout DAG, blast radius via graph reachability, versioned risk policy and priority | **Passed per user's test confirmation** |
| 5 — What-if planner | Candidate plans, hard safety gates, isolated simulation and scoring | **Passed per user's test confirmation** |
| 6 — Recovery & verifier | Resume/compensate/wait/manual, bounded retries, semantic checks | **Passed per user's test confirmation** |
| 7 — Predictive intelligence | Seeded generator, grouped temporal splits, RF/threshold baseline, metrics | **Passed per user confirmation** |
| 8 — Dashboard | React/Vite + Bootstrap, checkout, service health, visualization, incidents, fault lab, audit and research | Implemented; offline tests and production bundle pass; local DB/browser gate pending |
| 9 — Experiments | Fixed retry, fixed saga, proposed method, ablations | Identical seeds/configuration, measured comparisons and uncertainty |
| 10 — Packaging | Setup, demo playbook, report, tests, screenshots | Fresh-machine run and actual results; optional isolated restore only |

## Core story for the final demonstration

1. A customer checks out a synthetic SKU.
2. Order, reservation and simulated payment effects persist independently.
3. An injected failure prevents the normal completion or causes an unknown acknowledgment.
4. The system looks up actual effects, computes graph impact and risk, then evaluates candidates.
5. A safety-gated plan resumes or compensates the work.
6. Read-only semantic verification decides whether to close the incident.
7. The operator sees evidence, timing, decisions and an exportable history.

The present release implements a durable forward worker, bounded faults, receipt reconciliation,
graph analysis, versioned risk assessment and a risk-prioritized job queue. Advisory plan selection, durable approved-plan execution and semantic compensation verification are implemented. Advisory observation and predictive model evaluation are implemented. The Phase 8 dashboard is implemented. The Phase 9 isolated benchmark, measurement, comparisons and exports are implemented. The actual Phase 9 quick study is preserved. Phase 10 packages the measured pilot, implementation and live checklist. Full repeated research and final live acceptance remain required before strong research claims.
