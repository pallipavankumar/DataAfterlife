# SRS traceability — Phase 4

**Foundation status:** accepted (18 tests including real PostgreSQL, user-supplied output).
**Phase 2:** accepted per user's confirmation.
**Phase 3:** accepted per user's confirmation.
**Phase 4:** accepted per user's confirmation.
**Phase 5:** accepted per user's confirmation.
**Phase 6:** accepted per user's confirmation.
**Phase 7:** accepted per user confirmation; synthetic generator and advisory evaluation implemented.
**Phase 8:** dashboard implemented; offline validation passed, live acceptance pending.
**Phase 9:** isolated benchmark, comparisons, dashboard and export implemented; offline validation passed; quick live pilot observed and validated; full repeated study pending.
**Phase 10:** faculty demo, release checker and reproducible report implemented; final local integration and browser acceptance pending.
Schema support is not the same as working behaviour.

| Requirement | Phase 1 evidence / next required phase | Status |
|---|---|---|
| FR-01 | POST checkouts, frozen server price, unique key and request hash, duplicate conflict | Phase 2 accepted |
| FR-02 | Atomic job/saga intent and committed dispatch attempt; leased worker takeover | Phase 3 accepted |
| FR-03 | Five forward actions plus normal semantic verifier | Phase 2 accepted |
| FR-04 | Atomic receipts/outbox, measured attempts, deduplicated ACK/reconciliation events; actual probe and completed-attempt collector in P7 | Partial |
| FR-05 | Controlled failure taxonomy, unknown outcome, deadlock/timeout handling, incidents and evidence | Phase 3 accepted |
| FR-06 | Grouped run dataset, RF and threshold baseline, versioned local model, measured live advisory predictions/fallback | Phase 7 accepted per user confirmation |
| FR-07 | Validated DAG, reachable descendant analysis, reverse completed-step analysis | Phase 4 accepted |
| FR-08 | Normalized risk factors and contributions, policy versions, incident snapshot/history and priority | Phase 4 accepted |
| FR-09 | Five candidates and hard safety gates; persisted eligible/rejected decisions | Phase 5 accepted |
| FR-10 | Read-only double snapshot, deep copied forward/compensation projections | Phase 5 accepted |
| FR-11 | Versioned weighted objective, score components and observed/default estimates | Phase 5 accepted |
| FR-12 | Approved fresh plan, deterministic compensations, intent/attempt history, lease and fence; F6/F8 tests | Phase 6 accepted |
| FR-13 | Receipt/outbox-proven live execution prefix, version checks, terminal completed/compensated verifier | Phase 6 accepted |
| FR-14 | Unknown outcomes wait, synchronized receipt lookup, bounded rechecks and manual on exhaustion | Implemented forward path |
| FR-15 | Actual health, checkout, saga/timeline, incident, graph, assessment history and policy APIs; responsive dashboard and exports | Phase 8 implemented, live gate pending |
| FR-16 | Guarded seed/reset, F1-F8 paired isolated benchmark, uncertainty and JSON/CSV/HTML exports | Phase 9 quick benchmark verified from stored evidence; full study pending |
| FR-17 | Unique local credentials, guarded fault endpoint and admin audit; complete role enforcement later | Partial |
| FR-18 (optional) | Isolated backup/restore experiment after core | Not started |
| NFR-01 | DB constraints and unit tests; full safety suite P2–6 | Partial |
| NFR-02 | Actual probe latency; measured benchmark collection for detection, recovery, healthy p95; run pending | Partial |
| NFR-03 | Named volumes, durable job/attempts, separate worker process restart test | Phase 3 accepted |
| NFR-04 | Four independent loopback DBs, no real payment | Partial |
| NFR-05 | Versioned risk inputs, contribution breakdown, graph and immutable assessment history; advisory plan rationale, score and freshness | Partial |
| NFR-06 | Config guards, ignored credentials, read-only endpoints; runtime privileges/RBAC later | Partial |
| NFR-07 | Actual health errors and status; responsive UI and exports P8–9 | Partial |
| NFR-08 | Setup, pinned dependencies, seed/reset and test commands | Phase 1 accepted |
| NFR-09 | Modular services, typed API contracts, independent migration histories, graph/risk unit+integration tests | Phase 4 implemented |
| NFR-10 | Max three dispatches, 1/2/4-second backoff, finite deadline and manual review | Implemented forward path |
| INV-01 | Stock nonnegative/conservation constraints, conditional reservation | Phase 2 accepted |
| INV-02 | Normal-path semantic verification across three stores | Phase 2 accepted; resumed path tests pending |
| INV-03 | Live cancelled order, release/restock and zero net mock ledger | Phase 6 accepted |
| INV-04 | Unique order, reservation, command, capture/refund keys; cross-ledger checks later | Partial |
| INV-05 | Fenced receipt verification, synchronized reconciliation of UNKNOWN, interrupted attempt evidence | Implemented forward path |
| INV-06 | COMPLETED/COMPENSATED only after live verifier PASS; unknown and anomalies stay unresolved | Phase 6 accepted |
