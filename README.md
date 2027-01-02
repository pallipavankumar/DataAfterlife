# DataAfterlife

**An Adaptive, Risk-Aware Framework for Business-Aware Database Recovery and Cross-System Compensation**

Intelligent Database Systems | CPU-only academic prototype | v1.0 faculty-ready academic prototype

DataAfterlife is designed to recover an e-commerce workflow whose order, inventory and mock payment
operations are distributed across independent databases. It will reconcile the facts, identify affected
dependencies, assess business risk, simulate recovery plans, execute permitted actions and verify the
final business state. The finished system must never mark an unknown outcome as successful.

## Student quick start — use your own data

Double-click **`Run_DataAfterlife_Student.cmd`**. It starts the local FastAPI server and
persistent SQLite recovery workspaces without Docker. Open
[DataAfterlife Home](http://127.0.0.1:8000/dashboard/#home), choose **My data**, and
upload CSV, Excel (.xlsx), JSON, JSON Lines or TSV. No GPU or account is needed.
For a clean installation, Python 3.13 is recommended (the launcher installs the pinned
Python packages if needed). The compiled dashboard is included.

1. Inspect data quality and confirm relationships.
2. Select **Test a change**; preview a filtered deletion or update and its graph.
3. Select **Open recovery lab**. The server commits real SQL tables and a separate snapshot.
4. Create a controlled incident, inspect changed rows and broken references, then **Recover and verify**.
5. Export the recovered table/database and evidence with matching SHA-256 fingerprints.

Workspaces persist on disk under `artifacts/workspaces/` and are isolated by a browser-held
access key. Back up exported evidence before clearing browser site data. The original
files and connected PostgreSQL stores remain unchanged. The server uses generated
identifiers and bound values, never runs user-entered SQL, and rechecks matching records,
relationships and risk evidence. See the [submission guide](docs/submission-guide.md)
for reproducible demonstrations, tests, limitations and architecture.

**Optional advanced lab:** double-click `Run_DataAfterlife.cmd` with Docker running
to start the four PostgreSQL stores and worker for cross-system order compensation,
approval and research features. These demo-specific business policies do not apply
automatically to arbitrary uploaded data.

**Offline practice:** open `artifacts/DataAfterlife_Recovery_Workspace.html` in Chrome or
Edge. Unlike the server mode, offline recovery stores its database in IndexedDB.
The [file guide](docs/analyze-data.md) explains supported inputs and three demonstrations.

## Recovery approvals

Open [Approvals](http://127.0.0.1:8000/dashboard/#approvals) after upgrading the control database to
`control_0007`. Follow the [live demonstration and role guide](docs/recovery-approvals.md).
Use `artifacts/DataAfterlife_Approvals.html` for a standalone rehearsal with synthetic decisions.

## Operator dashboard

Open [SQL impact](http://127.0.0.1:8000/dashboard/#sql) or use
`artifacts/DataAfterlife_SQL_Impact.html` offline to review proposed single-table
updates and deletions. The sample shop supports row simulations. Imported or registered
schemas support structural analysis only. See [examples and scoring](docs/sql-impact.md).

**Schema explorer** is available at http://127.0.0.1:8000/dashboard/#schema.
Select a table to follow foreign keys, inspect composite keys and find dependent
tables. The built-in shop example and standalone `artifacts/DataAfterlife_Schema_Explorer.html`
also work without database access. See [database profiles and discovery](docs/schema-explorer.md)
to register a PostgreSQL, SQLite or optional MySQL source.

**New investigation tools.** For a presentation without a running server, open
`artifacts/DataAfterlife_Rehearsal.html` directly in Chrome or Edge. The same examples
are under Faculty demo > Rehearsal. These are synthetic examples. Use Overview >
Business impact for real local checkout evidence. Read [the investigation guide](docs/investigation.md)
for scan limits, replay semantics and recovery safety. Restart an older API to load
the new read-only routes, then hard-refresh the dashboard. No new migrations are needed.

Use Overview > Action queue to find unresolved incidents, then open Impact, Risk & history
or Recovery. Dependencies provides a read-only workflow preview and a searchable checkout
selector. The Workflow view shows directed dependencies, and Records groups operations by
shared record identity. Each live incident can compare its stored assessment with current
forward steps. Faculty demo separates the what-if walkthrough, readiness and saved results.

After changing the API, restart the existing server once to enable server-side filtering
before pagination. No migrations, data reset or Node process are needed to serve this build.

## Current implementation

Phase 1 passed all 18 offline and real PostgreSQL tests on the user's machine. The user confirmed
Phases 2–6 passed per user confirmation. Phase 4 added graph reachability,
versioned risk assessment, immutable risk history and risk-aware job priority. Phase 5 compared five safety-gated recovery plans. Phase 6 implements actual approved recovery execution with bounded retries, mock refunds and stock reversals, and authoritative semantic verification. Phase 7 adds measured telemetry and an evaluated advisory Random Forest. The control database advances to control_0006; business stores stay at 0002. Phase 7 passed per user confirmation. Phase 8 adds the React/Vite + Bootstrap recovery command center, actual read-only operational aggregates, saga search/pagination, and protected demo-admin audit access. Offline validation passed; live database and browser acceptance remain pending. Phase 9 adds real isolated research experiments and measured report exports; the user's completed quick benchmark is preserved and verified: three batches, 12 affected cases and three healthy controls. Phase 10 adds the Faculty Demo and evidence checks. Full repeated study, final real integration and browser acceptance remain pending.
All business data is synthetic; live telemetry measures the local demo. No payment integration or personal data.

| Database | Local port | Owner | Purpose |
|---|---:|---|---|
| dataafterlife_order | 55431 | da_order | Catalogue, orders, line items, service receipts/outbox |
| dataafterlife_inventory | 55432 | da_inventory | Stock, reservations, service receipts/outbox |
| dataafterlife_payment | 55433 | da_payment | Simulated payment and ledger, service receipts/outbox |
| dataafterlife_control | 55434 | da_control | Sagas, attempts, incidents, plans, jobs, events, policies, predictions, audit, experiments |

Four separate PostgreSQL containers and volumes are configured. Each has its own Alembic history
and connection pool. No cross-database foreign keys or distributed transaction are assumed.

```mermaid
flowchart TB
    API["FastAPI — health and catalogue"] --> ORDER[("Order DB")]
    API --> INV[("Inventory DB")]
    API --> PAY[("Payment DB")]
    API --> CTRL[("Control DB")]
    MIG["Alembic per-store migrations"] --> ORDER
    MIG --> INV
    MIG --> PAY
    MIG --> CTRL
```

## Windows setup

Prerequisites: Python 3.13 (tested; compatible Python versions must be verified), Docker Desktop
with Docker Compose, PowerShell, and free local ports 55431–55434 and 8000. No GPU is needed.

1. Open Docker Desktop, wait for the Linux engine to be running, and check:

   ```powershell
   docker info --format '{{.ServerVersion}}'
   ```

2. From `D:\IDB`, create the Python virtual environment, install pinned dependencies, start the
   four PostgreSQL containers, apply migrations, seed demo data, and run both test suites:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
   ```

   On the development machine, the pinned packages have already been installed globally; to
   use them instead of installing a virtual environment:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
   ```

   To only generate the ignored `.env` and validate the Compose configuration:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -PrepareOnly
   ```

3. Start the API and background durable worker:

   ```powershell
   .\start.ps1
   # Or, when using the installed system Python:
   .\start.ps1 -UseSystemPython
   ```

   For setup followed immediately by API startup use `.\start.ps1 -Setup`.
   Dashboard: **http://127.0.0.1:8000/dashboard/**
   Swagger: http://127.0.0.1:8000/docs

   To inspect worker output in a separate terminal, run `.\start.ps1 -UseSystemPython -ApiOnly`
   and then from the backend directory run `python -m app.worker`. Do not run a general worker
   during integration tests (the tests explicitly drive their own workers). The normal startup
   writes worker logs in `artifacts/worker.log` and `artifacts/worker-error.log`.

## First demonstration

| Endpoint | Expected behaviour |
|---|---|
| `GET /` | Project and phase information |
| `GET /health/live` | 200 when the API process responds; does not claim DB readiness |
| `GET /health/ready` | 200 only when all four stores are reachable, correctly identified and migrated; otherwise 503 |
| `GET /api/v1/health` | Same four-store readiness evidence with measured probe latency |
| `GET /api/v1/catalog` | Real SKU/price/stock reads from order and inventory; 503 if either query fails |
| `POST /api/v1/checkouts` | 202 after atomic durable saga and pending job creation; separate worker claims it |
| `GET /api/v1/sagas/{saga_id}` | Persisted saga state, ordered step details and verification |
| `GET /api/v1/sagas/{saga_id}/timeline` | Persisted attempts and chronological business/verification events |
| `GET /api/v1/incidents` | Actual incidents, filter by status and paginate |
| `GET /api/v1/incidents/{incident_id}` | Actual incident evidence and resolution status |
| `POST /api/v1/admin/faults` | Arm a bounded per-checkout controlled fault; requires local admin token header |
| `GET /api/v1/sagas/{saga_id}/dependencies` | Current checkout DAG, affected steps and linked record references |
| `GET /api/v1/incidents/{incident_id}/assessments` | Historical dependency/risk snapshots |
| `GET /api/v1/policies/active` | Active risk policy and version |
| `POST /api/v1/admin/risk-policy` | New immutable risk policy version with expected-version guard and admin token |

Healthy seed data: PHONE-01 costs INR 15,000 (1,500,000 paise), LAPTOP-01 INR 55,000,
HEADSET-01 INR 2,499. Prices and stock are synthetic. Actual quantities are read from the stores.
The initial policy weights follow SRS 8.3 and 8.5. Demo actor rows are role metadata only:
authentication and authorization are intentionally scheduled for later phases.

### Try a Phase 2 checkout

Open Swagger at http://127.0.0.1:8000/docs, expand POST /api/v1/checkouts, and use:

```json
{
  "customer_id": "demo-c001",
  "sku": "PHONE-01",
  "quantity": 1,
  "idempotency_key": "demo-checkout-001"
}
```

Copy the returned saga UUID to GET /api/v1/sagas/{saga_id}. The normal path runs:

```mermaid
flowchart LR
    A["Create order"] --> B["Reserve stock"] --> C["Mock payment"] --> D["Confirm order"] --> E["Commit stock"] --> F["Verify across stores"]
    F -->|PASS| G["COMPLETED"]
    F -->|FAIL or UNKNOWN| H["Nonterminal"]
```

The same key/payload returns the same saga, even if catalogue pricing later changes.
A changed payload with the same key returns 409. The price is frozen from the server catalogue,
in paise; clients cannot submit the amount. Insufficient stock now creates a nonretryable
MANUAL_REQUIRED saga with a FAILED reservation step and no payment (compensation is later).

### Phase 3 fault lab

The API atomically persists a pending job when it accepts a new checkout; only a separate
worker executes it. A worker claims with FOR UPDATE SKIP LOCKED, a bounded lease and an
increasing token. Every control-state write by the worker checks the lease; each service has its own
monotonic saga token serialized with effects. A synchronized receipt lookup checks an unknown
outcome before retry. Maximum three dispatch attempts per step with bounded 1/2/4-second
backoff; exhausted or permanent errors require manual review. Verification alone can complete a saga.

Run the supported demo script while API and worker are running:

```powershell
cd D:\IDB
.\scripts\demo-fault.ps1 -Scenario F2
```

The script reads the local admin token internally, arms a fault for a fresh idempotency key,
submits a synthetic checkout, polls the saga, and prints its persisted timeline.
Do not share the .env token. A pending checkout may hold stock; completion commits it.
Phase 4 also prints the incident risk score, tier, dependency path, affected steps, and each
factor's normalized value, weight and contribution.

| Scenario | Controlled fault | Expected outcome |
|---|---|---|
| F1 | Timeout before confirm commit | Reconcile absence, retry same command |
| F2 | ACK lost after mock capture committed | Reconcile receipt, no second capture |
| F3 | Simulated payment unavailability | Wait, reconcile, retry |
| F4 | Simulated order unavailability | Wait, reconcile, retry |
| F5 | Simulated inventory deadlock | Wait, reconcile, retry |
| F7 | Worker exits after committed capture, before coordinator ACK | Restart a worker after lease expiry, reconcile before continuing |

These are controlled service-boundary wrappers, not real database outages/deadlocks. F7 exits the
real worker process with code 75 and requires a new worker process. For F7, use API-only mode
with a foreground worker, run the script with -Scenario F7, wait at least 15 seconds (default
lease), then restart python -m app.worker in the worker terminal. The integration test runs
two separate processes with a 5-second lease. Lost ACK is not permission to charge again.

### Phase 4: dependency and risk analysis

The NetworkX checkout DAG validates known nodes and rejects cycles. For a failed CONFIRM_ORDER,
reachable affected steps are CONFIRM_ORDER and COMMIT_STOCK (2/5); completed predecessors
are listed separately in reverse topological order as analysis-only candidates. Verification
failures conservatively affect the entire checkout graph. Record references are deterministic
identities, not proof of effects unless the associated step was acknowledged.

The default versioned policy follows SRS 8.3:

```text
Risk = 100 × (0.25 A + 0.20 S + 0.25 I + 0.15 D + 0.15 U)
A = min(frozen amount / 1,500,000 paise, 1)
S = min(elapsed time / 10,000 ms, 1)
I = 0 routine, 0.5 delayed, 1 possible/acknowledged payment or verification affected
D = affected workflow steps / five checkout steps
U = 0 known, 0.5 partial evidence, 1 uncertain without acknowledged effects
```

LOW <40, MEDIUM 40–69.99, HIGH ≥70. The formula's SRS worked example (A=1, S=.7,
I=1, D=.4, U=.5) gives 77.5/HIGH; this is a test fixture, not a measured incident.
Actual incident values are persisted at each reassessment from stored checkout and step evidence.
Risk measures priority, not probability or permission to bypass a safety guard. Eligible
jobs are sorted by stored risk descending, oldest incident first for ties; jobs due for at
least 30 seconds receive aging priority.

Read the active policy before updating it. With the local admin token in the request header,
POST /api/v1/admin/risk-policy accepts an expected_policy_version, a positive
amount_threshold_minor, a positive sla_ms and all five risk_weights summing to 1. A stale
expected version returns 409. Existing policy settings governing future compensation/retries
are not altered; historical scores remain on their original version. New assessments use
the current version. Older resolved incidents without assessment history remain unscored.

### Phase 5: advisory recovery planner

Start the API **without a general worker**, then use a second PowerShell terminal:

```powershell
cd D:\IDB
.\start.ps1 -UseSystemPython -ApiOnly
# Second terminal:
.\scripts\demo-plan.ps1 -UseSystemPython
```

The script submits a fresh synthetic checkout, runs one worker claim with a lost
payment acknowledgment (F2), and compares all five plans on a snapshot of the
actual order, stock, payment, receipt/outbox and control facts. No plan is executed.
Resume skips the already-committed payment; compensation predicts a mock refund,
stock release and order cancellation. A later worker run can resume the normal
checkout; plan evidence becomes stale when the snapshot, policy or incident changes.

| API endpoint (demo admin token) | Result |
|---|---|
| POST /api/v1/incidents/{incident_id}/simulate | 201: persisted comparison, selected advisory plan, safety gates, score components |
| GET /api/v1/incidents/{incident_id}/plans | Latest comparison and current freshness |
| GET /api/v1/incidents/{incident_id}/plans?simulation_id=UUID | Historical comparison; outdated eligible/selected plans are STALE |

The SRS objective minimizes J = .35T + .30C + .20B + .15F by default. Costs and
disruption use documented normalized demo defaults; the time and failure estimates
use recent finished attempts if at least five samples and three successes exist,
otherwise explicit conservative defaults. The failure component is a heuristic,
not a calibrated probability. Rejected plans have no ranking score. Unknown
effects, active workers, contradictory receipts/facts, version changes and
unavailable stores block terminal projections; wait is bounded, otherwise manual
review is required. Each store is queried in read-only repeatable-read transactions;
two cross-store passes detect changes, but this is not a globally atomic snapshot.

Phase 6 now provides an explicit approved-plan executor and live verification; the simulation endpoint itself remains read-only for business effects. The demo leaves a synthetic interrupted checkout pending
until a worker resumes it or it expires; use fresh test keys and avoid running
a general worker during the demonstration.

### Phase 6: actual recovery and compensation

Use API-only startup in one terminal, then execute a controlled demonstration in a second:

```powershell
cd D:\IDB
.\start.ps1 -UseSystemPython -ApiOnly
# Second terminal:
.\scripts\demo-recovery.ps1 -UseSystemPython -Scenario F6
# Real worker exit after mock refund, then lease takeover:
.\scripts\demo-recovery.ps1 -UseSystemPython -Scenario F8
```

F6 causes a permanent known confirmation rejection after the mock payment capture.
The planner recommends compensation; the script approves the eligible candidate,
queues recovery, and checks actual live cancellation, released stock, zero net payment
and incident resolution. F8 creates the same initial rejection and deliberately exits
the worker after refund commit, before control acknowledgment. The script waits for
lease expiry and starts a new process to reconcile the existing refund and continue.

| Endpoint | Contract |
|---|---|
| POST /api/v1/incidents/{incident_id}/execute | Legacy admin shortcut below INR 15,000 only for incidents without a review record. Requires plan_id and expected_snapshot_version. Returns 202 for a durable run or 409 on conflict |
| GET /api/v1/recovery-runs/{run_id} | Admin token; run state, actual action and attempt records, error and verification |

Only one active execution is permitted; repeated approval of the same plan returns
its existing run. The worker rechecks policy, approved facts and receipt prefix
under its lease before dispatch. Compensation uses local atomic, fenced commands:
REFUND_PAYMENT, CANCEL_ORDER, RELEASE_STOCK or RESTOCK_STOCK. Every effect has its
own deterministic receipt and outbox. Terminal states are based on re-read live
facts rather than dry-run output. Stale, unexplained or unavailable evidence stays
nonterminal; a partially executed recovery cannot be sent back to forward checkout.
Unrelated stock-version changes may conservatively invalidate the plan. All payments
are mock; no shipping/fulfillment system exists in this demo.

### Phase 7: predictive failure warning

Install the pinned CPU-only ML stack using setup (or existing system Python).
The versioned locally generated model is in artifacts/ml. Reproduce the complete
dataset and evaluated model with:

```powershell
cd D:\IDB\backend
python -m app.prediction.train --seed 42 --runs 100 --checkouts 100
# train again on the checksum-verified existing data:
python -m app.prediction.train --reuse-data --seed 42
```

10,000 synthetic transactions, 19,200 windows, 1,003 simulated fault intervals
and grouped chronological 70/15/15 splits. Actual held-out (15 independent runs,
2,880 eligible windows, 427 positives):

| Metric | Random Forest | Error-rate baseline |
|---|---:|---:|
| Recall | 70.02% | 59.72% |
| Precision | 15.62% | 17.59% |
| F1 | 0.2554 | 0.2717 |
| Average precision (PR-AUC) | 0.1933 | 0.1582 |
| Median lead time among detected onsets | 25s | 25s |

Random Forest catches more failures but has worse F1 and high false alerts.
These are measured, synthetic-only results—not a production-valid predictor.
The training pipeline uses only train-fitted imputation and encoding; depth and
threshold are selected on validation. Full counts, confusion matrices, split IDs,
held-out scores and model metadata are saved under artifacts/ml.

Normal startup launches the durable worker and an independent advisory monitor:

```powershell
cd D:\IDB
.\start.ps1 -UseSystemPython
# After at least 40 seconds of monitor sampling, in a second terminal:
.\scripts\demo-prediction.ps1 -CreateCheckout
# After the next sample:
.\scripts\demo-prediction.ps1
```

The optional CreateCheckout switch consumes one synthetic SKU through normal
checkout. Normal start stops both children when the API exits. API-only startup
runs neither worker nor monitor; -NoMonitor starts API and worker only.
For a one-shot sample use python -m app.monitor --once from backend.

| API | Evidence |
|---|---|
| GET /api/v1/model | Local model availability, version, evaluated synthetic metrics |
| GET /api/v1/predictions?latest=true | Latest persisted observation per service |
| GET /api/v1/predictions?service=payment&limit=60 | Historical forecasts/fallback, feature window, quality, staleness |
| POST /api/v1/admin/predictions/refresh | Admin token, one measured sampling cycle |

The monitor reads actual health probes and finished attempt journals over the
preceding 60 seconds. It never invents availability or triggers recovery.
Missing model, poor telemetry or stale artifact produces a deterministic observed
warning with NULL probability. More than 30s-old history is stale; current
probability and warning are null. The 30s-ahead RF score is uncalibrated and
advisory only. No automated real-world or destructive decisions are supported.
Stop all three processes before integration tests.

## Independent CLI commands

```powershell
cd backend
python -m app.cli migrate                   # all four
python -m app.cli migrate --store order     # one independent history
python -m app.cli migrate --store order --sql  # offline render without connection
python -m app.cli seed                      # additive and repeatable
python -m app.cli health
python -m pytest -q                         # offline checks, integration skipped
$env:DA_INTEGRATION = "1"
python -m pytest -q                         # require real database connections
Remove-Item Env:DA_INTEGRATION
```

Use `..\.venv\Scripts\python.exe` instead of `python` from the backend directory
if using the project venv. The setup script automatically runs the real integration tests.

## Controlled database stop and reset

`docker compose stop payment-db` stops just the payment service for a health demonstration.
`docker compose start payment-db` brings it back. This does not delete persisted data.

For an intentional reset, **stop the API and all future worker processes first**. The following
clears only the allow-listed demo tables in the four named DataAfterlife databases and reseeds.
It is not a backup or an atomic cross-store operation. If interrupted, run the reset again.
The script rejects non-demo mode, invalid identities, unavailable/missing migrations, duplicate
credentials, running jobs, and missing confirmation.

```powershell
cd backend
python -m app.cli reset --confirm RESET-DATAAFTERLIFE
```

Do not run `docker compose down -v` unless you intend to delete all local database volumes.
The usual `docker compose down` preserves volumes. Keep `.env` safe: changing passwords in it
does not automatically change credentials already initialized inside PostgreSQL volumes.

## Repository map

```text
D:\IDB
  docker-compose.yml          four isolated stores and named volumes
  .env.example                parameterized local configuration
  start.ps1                   local API startup
  scripts/setup.ps1           guarded bootstrap, migration, seed, tests
  backend/
    app/                      settings, API, worker, services, verifier, dependency and risk analysis
    migrations/               four independent Alembic revision directories
    tests/                    offline unit/API tests and real PostgreSQL integration tests
    requirements-lock.txt     pinned Windows dependencies
  docs/
    implementation-plan.md   phase gates and future architecture
    traceability.md           SRS requirements and phase status
    phase1-test-report.md     accepted foundation evidence
    phase2-test-report.md     user-confirmed Phase 2 evidence
    phase3-test-report.md     user-confirmed Phase 3 evidence
    phase4-test-report.md     Phase 4 verification evidence
    phase5-test-report.md     Phase 5 verification evidence
    phase6-test-report.md     Phase 6 acceptance and limitations
    phase7-test-report.md     Phase 7 actual model evaluation and acceptance
    phase9-test-report.md     Phase 9 offline tests and pending live gate
```

## Security and limitations

Only loopback connections, four unique local passwords, DB identity validation and explicit reset
confirmation and a local fault-admin token are implemented. The local PostgreSQL bootstrap owners are privileged within their own
demo containers; restricted runtime grants and application RBAC are still future work. No remote
access, production use, real payment, policy bypass or production prediction claims are supported
at v1.0. See the traceability matrix and test report before progressing.

## Phase 8 - Recovery command center

The production bundle in the checkpoint is served by FastAPI at **http://127.0.0.1:8000/dashboard/**.
Start the API, worker and monitor with `./start.ps1 -UseSystemPython` (or `./start.ps1` for a virtual environment).
No separate Node process is needed after a build.

To rebuild with Node.js 22.12+ (the development machine has Node 22.20.0):

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-dashboard.ps1
# Fresh dependency installation, if needed:
powershell -ExecutionPolicy Bypass -File .\scripts\setup-dashboard.ps1 -Install
```

Choose Sign in with the local role token for each tab. Keep tokens private.
Tokens stay in tab memory. The server authorizes the operator, two administrator identities
and the auditor separately. These local demo credentials are unsuitable for production.

| Page | Demonstration |
|---|---|
| Overview | Real transaction totals, unresolved incidents, verified outcomes, measured median recovery time, readiness, trend and p95 command latency |
| Checkouts | Server-priced synthetic checkout with same-key retry, register pagination/search, steps, ledger verification and persisted events |
| Approvals | Operator requests, decision reasons, separate reviewers and incident reports |
| Incident workbench | Risk contributions and history, dependency edges and affected nodes, advisory plans, explicit versioned approval, real run state and verification |
| Fault lab | Eight bounded scenarios; scope one new checkout by idempotency key and observe the worker. F7/F8 can deliberately exit the worker; restart the startup script |
| Predictions | Current vs stale telemetry, fallback/no-score distinction, held-out synthetic RF versus baseline metrics and manifest export |
| Audit & policy | Protected paginated audit register and evidence export; guarded versioned risk-policy update |

For the live acceptance gate, stop the worker/API before running integration checks:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
powershell -ExecutionPolicy Bypass -File .\scripts\setup-dashboard.ps1
.\start.ps1 -UseSystemPython
```

Open the dashboard, verify 4/4 stores ready, create a checkout and inspect its terminal verification.
Connect admin, use F6 with a product that has stock, observe the linked incident, simulate if still
unresolved, have an operator request a fresh eligible plan and review it in Approvals.
A worker may already recover an incident; do not force a second execution. Inspect audit, predictions
and browser responsiveness. For crash scenarios stop and restart the script; the worker resumes
using durable evidence. Dashboard code never injects faults without operator action.

Live database and browser acceptance is pending; no benchmark/experiment results are fabricated.
 
## Phase 9 - Research experiments

Phase 9 adds an isolated reproducible benchmark: three recovery strategies and four ablations,
matched seeded fault workloads, real durable execution, independent semantic verification,
measured recovery and detection latency, duplicate effects, normalized disruption cost,
healthy controls, uncertainty and paired comparisons. It creates separate PostgreSQL containers
on ports 56431-56434, leaving the normal demo data untouched. The Research experiments page
reads actual report files and supports CSV, JSON and printable HTML exports.

With Docker running, restart the API using the updated startup script, then in another PowerShell:

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\run-experiments.ps1 -UseSystemPython -Quick -Repeats 1
```

Open http://127.0.0.1:8000/dashboard/#research. The quick run is a smoke test, not a
research conclusion. Full pilot: omit -Quick and use -Repeats 2. A 30-repeat full study
with -WarmupSeconds 40 can take hours and should follow the successful pilot.
See [experiment protocol](experiments/README.md) for fair-comparison details, limitations,
and acceptance criteria. The [Phase 9 test report](docs/phase9-test-report.md) records
134 passed/41 skipped Python tests, 5 passed frontend tests and a successful production
build. The user has since completed a real quick benchmark (see Phase 10 evidence below). The full repeated study and final integration are pending.

## Phase 10 - Faculty demonstration and release (v1.0)

Restart the existing server to load this version. With Docker Desktop running:

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
powershell -ExecutionPolicy Bypass -File .\start.ps1 -UseSystemPython
```

Open http://127.0.0.1:8000/dashboard/#faculty/live. In another PowerShell terminal run:

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\check-release.ps1 -UseSystemPython -Live
```

The Faculty Demo offers a guided, manually marked review checklist, live health, file
integrity checks, research comparison and evidence exports. The release check is read-only.
The previous completed quick study is preserved and checked, not regenerated or fabricated.
For an updated printable project report after a later full benchmark:

```powershell
cd D:\IDB\backend
python -m app.research_report
```

This writes artifacts/release/DataAfterlife_Project_Report.html and release-evidence.json
using the best complete consistent study (prefers full coverage and more measured cases).
Open the HTML report in a browser; print to PDF if desired. Read
[faculty demo playbook](docs/faculty-demo-guide.md),
[release notes](docs/release-notes.md), and
[final validation record](docs/phase10-test-report.md).

The checkpoint is an academic prototype, not a production or fully peer-reviewed research
release. The real quick benchmark has one repeat only. Final user-side integration/browser
verification, screenshots and the full repeated experiment are outstanding.
