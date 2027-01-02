# Submission verification — 2 January 2027

## Test results

| Check | Observed result |
| --- | --- |
| Backend automated suite | 181 passed; 46 PostgreSQL-dependent cases skipped |
| Frontend automated suite | 45 passed, 0 failed |
| New SQLite workspace tests | 11 passed within backend suite (including actual frontend parser → API contract) |
| Production dashboard build | Successful |
| Offline recovery workspace build | Successful |
| Student launcher preflight | Successful |
| Docker/PostgreSQL integration rerun | Blocked by Windows Docker engine access denial in this session |
| Browser visual/end-to-end rerun | Not verified in this session: local HTTP connection timed out from the execution sandbox |

## Measured synthetic finance dataset scale check

One real FastAPI/SQLite TestClient run, two dynamically imported tables, 4,000 accounts and 8,000 transactions. This dataset is synthetic and not real customer data.

| Metric | Before incident | After incident | After recovery |
| --- | ---: | ---: | ---: |
| Stored records | 12,000 | 11,000 | 12,000 |
| Missing original records | 0 | 1,000 | 0 |
| Broken references | 0 | 2,000 | 0 |
| Exact match to snapshot | Yes | No | Yes |

Original snapshot SHA-256: `1cd18161fd3648cfebd2b4675f24ba8c5db74395e7e6ff90d7f0ed85470447f6`

Recovered data SHA-256: `1cd18161fd3648cfebd2b4675f24ba8c5db74395e7e6ff90d7f0ed85470447f6`

- Snapshot creation: 507.29 ms
- Controlled incident: 438.94 ms
- Recovery and exact verification: 469.57 ms

Timings are one observed local TestClient run, include API serialization, and are not a network/browser benchmark or a guarantee for all datasets. Reproduce with `python scripts/verify-dataset-recovery.py`. Each independent run creates new workspace identifiers, therefore its fingerprint can differ between runs while its before/recovered pair must match. Machine-readable output: `artifacts/submission-scale-check.json`.

The previous PostgreSQL experimental evidence remains historical, not newly rerun. The new generic recovery does not apply business-specific compensation to arbitrary domains.
