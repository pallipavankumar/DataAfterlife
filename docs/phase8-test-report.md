# Phase 8 test report — Recovery command center

## Scope
React 19, Vite 7, Bootstrap 5, responsive original dark command center; FastAPI serves
the built bundle from /dashboard/. Read-only dashboard totals, trends, p95 latency,
filtered saga register and admin audit endpoint. No migrations or database revisions
changed. All four stores remain independent. The existing backend remains responsible
for idempotency, fencing, authoritative verification and recovery approval.

## Observed automated results
- Python: 112 passed, 37 skipped (requires four real PostgreSQL stores), final run 8.24 sec.
- Node: 4 passed (approval safety preconditions, routing/format semantics, request
  token/body contract, readiness vs API error handling).
- Vite production build: success, 1,584 modules transformed.
- FastAPI TestClient: index and compiled CSS/JS assets return 200, input validation and
  protected session/audit access pass, unavailable control store returns truthful 503.
- Dependency lock: 70 packages, direct dependencies pinned; offline npm ci dry-run
  successful. Registry access was blocked so the production build used matching
  already installed open-source packages copied locally; a fresh online install
  did not run in this session.
- PostgreSQL integration: one additional test verifies real aggregate sums, filtered
  checkout amount, attempt evidence, and protected audit pagination. Pending.
- Browser preview: local API process started; shell HTTP timed out and in-app browser
  route was unavailable. Visual and live interaction acceptance not completed here.

## Live gate
1. Stop prior app/worker/monitor, retain Docker containers. Run setup.ps1 -SkipInstall.
   Expect 149 Python tests if all real integration tests pass. Do not reset data.
2. Run scripts/setup-dashboard.ps1 (4 Node tests, build) if rebuilding.
3. Run start.ps1 -UseSystemPython and open http://127.0.0.1:8000/dashboard/.
4. Confirm 4/4 readiness, real checkout and timeline with completed verification.
5. Admin connect using local demo token. Observe a bounded F6 experiment; inspect
   incident risk, graph, simulation rationale, snapshot freshness; explicitly approve
   only if fresh and eligible. Observe actual run and semantic verification. Automatic
   recovery may resolve the incident before approval; do not force further writes.
6. Inspect predictions and model evaluation (synthetic-only, low precision), audit
   evidence/export, policy read view; verify narrow-width layout and keyboard navigation.
7. If testing F7/F8, remember the worker can deliberately exit; restart the startup
   script and verify durable recovery. No real payment or database-host fault occurs.

## Known limits
Demo token, not full RBAC; local-only service. No production predictive validity;
advisory results do not authorize actions. Polling rather than WebSocket push.
Research strategy comparison and benchmark experiments are Phase 9 deliverables.
