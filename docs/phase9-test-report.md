# Phase 9 implementation and test record

**Status: implemented; offline validation passed; local PostgreSQL, browser and measured pilot acceptance pending.**

| Check | Actual result |
|---|---|
| Backend pytest | 134 passed, 41 skipped (database-dependent) |
| Frontend Node tests | 5 passed |
| Vite production build | Passed, 1,585 modules transformed |
| Benchmark CLI help | Passed |
| Local Docker preflight | Blocked: Docker daemon inaccessible in agent session |
| Database health from agent session | 0/4 reachable |
| Full isolated benchmark | Not run |
| Live dashboard acceptance | Not verified in agent session |

The Phase 9 tests cover seed reproducibility and matching, safety-gated selection,
FIFO versus risk/aging and graph ablation, aggregation and uncertainty, paired comparison,
report serialization/export, read-only API routing and invalid report identities.
Four new PostgreSQL smoke tests exercise fixed retry versus fixed saga, proposed
compensation after durable interruption and proposed forward reconciliation; they
are among the skipped tests here and must run against local PostgreSQL.

The existing Phase 1-7 acceptance remains recorded from the user's confirmations.
Phase 8 was built offline but its live acceptance should be checked with Phase 9.
The Docker failure was an access restriction on the agent session, not a confirmed issue
with the user's running Docker Desktop. No benchmark outcomes, timing values, recovery
percentages or claim of superiority have been fabricated.

## User acceptance commands (Windows PowerShell)

Stop the existing API and worker with Ctrl+C before running the real integration suite.
Keep Docker Desktop open.

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
.\start.ps1 -UseSystemPython
```

The full backend suite contains 175 collected tests at this checkpoint (134 offline and
41 database-dependent); verify actual local output rather than assuming all pass.
In a separate PowerShell window:

```powershell
cd D:\IDB
powershell -ExecutionPolicy Bypass -File .\scripts\run-experiments.ps1 -UseSystemPython -Quick -Repeats 1
```

Open or refresh http://127.0.0.1:8000/dashboard/#research after the updated API starts.
The quick run should report 3 completed batches; 12 affected + 3 healthy measured cases.
Exact outcomes and timing are observed, not predetermined. Run the full two-repeat
pilot and eventually 30 repeats only after verifying the quick gate. See
experiments/README.md for comparator details, statistical definitions and limitations.

## Subsequent actual local execution

The user completed run 0c1f770f-4f0b-46c2-b1e4-2176ae72420f, seed 42, one repeat, F2/F6/F7/F8 and three strategies. All 3 batches and 15 measured cases were exported. Phase 10 recomputed the paired design, report rows and aggregates and compared CSV exports; all checks passed. All 12 affected faults observed; 3/3 healthy verified; 0 extra logical effects across all 15 cases. Proposed: 4/4 verified (2 completed, 2 compensated); fixed retry: 2/4 verified and 2 manual required; fixed saga: 4/4 verified (1 completed, 3 compensated). There were no model-scored windows or warnings in this run. This is an actual quick smoke pilot, not proof of superiority or completion of all four ablations. See Phase 10 test report and full saved run.
