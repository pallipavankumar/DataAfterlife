# DataAfterlife v1.0 - Release notes

## What changed

- Phase 10 adds the Faculty Demo dashboard, guided checklist and GET-only evidence endpoint.
- Release checking verifies the production bundle, generated dataset SHA-256, model-to-dataset
  linkage and model artifact SHA-256. It replays the seeded benchmark design, checks matched
  cases, recomputes aggregates, validates per-case verified labels and compares CSV values.
- The original completed quick run is retained, with its own run manifest, source hash,
  timestamps, CSV files and figures. Its hash describes the Phase 9 benchmark code, not the
  current Phase 10 release. A higher-coverage complete consistent study is preferred when available.
- The project includes source, pinned backend/frontend dependencies, built dashboard, migrations,
  synthetic datasets, model, actual quick experiment result, research protocol, faculty playbook
  and test reports. No database passwords, admin token, live database volumes or logs are included.
- No schema migration, production authorization change, automatic new checkout, reset, or
  automatic fault injection was added in this release.

## Commands

```powershell
cd D:\IDB
# Stop previous API/worker first; Docker Desktop running
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1 -SkipInstall
powershell -ExecutionPolicy Bypass -File .\start.ps1 -UseSystemPython
# In another terminal, GET-only live checks:
powershell -ExecutionPolicy Bypass -File .\scripts\check-release.ps1 -UseSystemPython -Live
```

On a fresh machine, omit -SkipInstall and -UseSystemPython for the venv. The supplied
frontend production bundle does not need Node to serve; rebuild with scripts/setup-dashboard.ps1
-Install if changing frontend source. The setup script adds seed records without resetting existing
business data. Keep .env private and do not change existing DB credentials while volumes depend on them.

Open http://127.0.0.1:8000/dashboard/#faculty/live.
The evidence command without -Live validates only saved local artifact consistency.
It is not a fresh machine test or authentication of report provenance against malicious edits.
The optional live check additionally requires current API version and all four stores ready.

## Research boundary

The actual quick benchmark completed 3 batches (12 affected and 3 healthy). The proposed
method verified 4/4 affected, fixed saga 4/4 and fixed retry 2/4. All faults were observed,
no extra logical effects were recorded, and all healthy controls verified. These observations
are from a single seed/repeat with F2/F6/F7/F8 only. No model-scored windows or warnings in
the run; no predictive benefit established. Four ablations and all eight faults are
implemented but have not been measured in the preserved run. Full study needs a longer
wall-clock execution, ideally at least 30 repeats plus warmup and separate external validation.

Phase 10 is a local academic prototype, not a production recovery system. The user's
completed benchmark establishes real execution of the isolated runner; it does not establish
that all real tests passed or that the new Faculty Demo was visually verified. Local Docker
and loopback HTTP were inaccessible to the agent's session; final real integration,
browser screenshots and clean-machine rehearsal remain user acceptance steps.
