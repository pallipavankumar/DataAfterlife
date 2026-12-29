# Phase 10 - Release validation record

## Observed test results

| Check | Result |
|---|---|
| Python suite in agent session | 141 passed, 41 skipped; 182 collected |
| Node frontend | 6 passed |
| Vite production build | Passed; 1,586 modules |
| Report rendering | Generated from actual validated saved pilot and model manifest |
| Release evidence | Dashboard asset, exhaustive dataset-file SHA-256, model SHA-256 and dataset linkage, saved benchmark design/rows/aggregates/CSV consistency passed |
| Final Docker API and loopback check in agent session | Docker local named pipe access denied, live API request timed out |
| Final real database integration suite | Not run by agent; 41 tests skipped |
| Live visual, keyboard and screenshot verification of v1.0 | Not performed; restart the API and follow demo playbook |
| Fresh-machine setup | Not performed; pinned setup and built assets included |

New offline tests cover complete report pairing, tampered case parameters and duplicated
saga/case identities, false verification labels and aggregates, mismatched or missing
export evidence, observed safety checks, no-write evidence endpoint, missing-data and
pilot-specific report rendering. The release checker verifies consistency and SHA-256
for local artifacts; it is not signed provenance or proof of active service health.

## Observed actual benchmark evidence

Run: 0c1f770f-4f0b-46c2-b1e4-2176ae72420f (seed 42; 1 repeat;
F2/F6/F7/F8; actual isolated PostgreSQL). 3 of 3 batches, 12 affected + 3 healthy,
all 12 injected faults observed, all 3 healthy verified, 0 extra logical effects
across all 15 measured cases.

| Strategy | Verified | Completed | Compensated | Unresolved | Median recovery (verified only, ms) | Mean cost proxy |
|---|---:|---:|---:|---:|---:|---:|
| Fixed retry | 2/4 | 2 | 0 | 2 | 797.5 (n=2) | 0.260 |
| Fixed saga | 4/4 | 1 | 3 | 0 | 1773.9 (n=4) | 0.610 |
| DataAfterlife | 4/4 | 2 | 2 | 0 | 1779.9 (n=4) | 0.411 |

Paired proposed vs fixed retry: +50 percentage points verified, median recovery difference
-143.8 ms among two jointly verified cases. Proposed vs fixed saga: equal verified count,
median recovery difference +487.8 ms among four jointly verified cases. No conclusion that
the proposed method is always faster or universally superior. The proposed arm had one more
completed order and one fewer compensation than fixed saga, alongside a lower illustrative
disruption proxy in this pilot. No uncertainty estimate for combined rates from a single
repeat cluster. All underlying timestamps, measurement evidence, workload and source hashes
are preserved in the original report.json. 0 model-scored windows and 0 advisory warnings:
the run did not test prediction benefit.

## Remaining user acceptance

1. Stop older API/worker and monitor; run setup.ps1 -SkipInstall on local Docker. Expect
   182 collected backend tests; review actual result rather than assuming all pass.
2. Start updated v1.0 API, open Faculty Demo, execute check-release.ps1 -Live.
3. Follow the faculty playbook and capture actual screenshots of verified states.
4. If all passes, perform the all-strategy all-fault two-repeat pilot, followed as feasible
   by the 30-repeat study with warmup. No research superiority or publishable statistical
   conclusion should be inferred from this initial quick pilot.
