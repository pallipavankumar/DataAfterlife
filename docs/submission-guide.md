# DataAfterlife — submission and faculty demonstration

**Project title:** DataAfterlife: An Adaptive, Risk-Aware Framework for Business-Aware Database Recovery and Cross-System Compensation

**Objective:** Detect the impact of a database incident, identify dependent records, estimate its risk, select a safe recovery approach, and verify restoration. The practical system has two independent modes: a domain-independent dataset recovery workspace and an advanced four-store e-commerce compensation laboratory.

## Run the working project

1. Extract the submission ZIP to a normal local folder.
2. Double-click **Run_DataAfterlife_Student.cmd**. Python 3.13 is recommended. The included dashboard needs no Node installation; the launcher installs missing pinned Python packages if necessary (internet is needed for first-time dependency installation).
3. Open http://127.0.0.1:8000/dashboard/#home in Chrome or Edge. Keep the server terminal open.
4. Click **Upload your dataset**. No Docker or login is needed for this path.

If Python dependencies are already installed, the equivalent command is:
```powershell
.\start.ps1 -UseSystemPython -ApiOnly
```

For the optional research and live cross-system demonstration, close the student server first, start Docker Desktop, and double-click **Run_DataAfterlife.cmd**. Follow [faculty-demo-guide.md](faculty-demo-guide.md) for the protected production-like simulator. Do not connect a production database or use real payment credentials.

## Recommended faculty presentation (own input, 5–7 minutes)

| Step | Action | What to explain |
|---|---|---|
| 1 | Upload a CSV, XLSX or JSON file. Select related files together. | The schema is inferred at runtime; no fixed table or column is required. |
| 2 | Inspect the quality summary and record table. | Missing values, duplicates, key candidates and unusual numeric values are evidence, not automatic corrections. |
| 3 | Select Dependencies and confirm correct parent/child mappings. | Nodes represent user tables; edges represent confirmed dependencies. |
| 4 | Test a change: DELETE or UPDATE with a filter. | Preview matching records, downstream impact and rule-based risk. No mutation yet. |
| 5 | Open recovery lab. | The API builds actual SQLite tables plus independent snapshot tables on disk. Its own validation and impact calculations run before saving. |
| 6 | Create controlled incident and confirm. | A transaction actually deletes/updates the selected rows. Inspect the current database and reference checks. |
| 7 | Recover and verify. | Restore missing/modified rows atomically. Compare every record and value AND the full SHA-256 snapshot fingerprint. |
| 8 | Export evidence and full recovered data. | Show the audit timeline and matching fingerprints. Original uploaded files remain untouched. |

### Reproducible test examples

- **Library JSON:** use `datasets/file-examples/Library.json`; confirm books → loans → returns dependencies, select books and delete book_id B001. The original 5 rows become 4, one loan reference breaks, and the affected chain includes one loan and one return. Restoring returns all 5 rows with an exact fingerprint.
- **Student CSV:** use `datasets/file-examples/Students.csv`; delete student_id 101. The original 3 records become 2 and return to 3. With no confirmed links there are no dependency edges.
- **Weather XLSX:** use `datasets/file-examples/Weather.xlsx`. Inspect its Stations and Readings sheets, confirm the station key, and choose a filtered change. Existing unmatched references remain in the restored original state; recovery does not invent missing records.
- **Real incident before upload:** use the separate Recover records tab with an earlier backup and stable unique key to identify missing, changed and added records. This creates an exported recovered copy, not a write into your original system.

## Architecture

```
CSV / Excel / JSON / JSONL / TSV
        |
React parser & profiler -> confirm relationship edges -> preview risk/impact
        |
FastAPI workspace API (local, scoped access key)
        |
        +--> SQLite data_N tables (actual mutable records)
        +--> SQLite backup_N tables (snapshot, hashed)
        +--> metadata and audit evidence
        |
Controlled incident -> observed differences -> recovery transaction
        |
Exact record/value + SHA-256 verification -> JSON/CSV + evidence
```

Advanced mode separately supports PostgreSQL order/inventory/payment/control stores,
durable workflows, compensating transactions, policy/approval, risk analysis,
event/replay evidence and advisory experimental prediction. The generic mode never
runs the e-commerce rules against unrelated data.

## Security, limits and practical scope

- Localhost service only. Files are parsed in the browser; only opening the server recovery lab sends parsed data to the local server. Original files and live PostgreSQL data are never mutated by imported-data recovery. Uploaded data, access keys and workspace databases must not be committed to Git.
- Use ordinary structured data: up to 16 files/tables, 12 MB file bytes, 100,000 records, 600,000 cells, and 250 columns per table. XLSX uses cached values and supports ordinary workbooks, not formula recalculation or formatting reconstruction; long integers must be represented as text.
- The mutation language intentionally supports a single filtered DELETE or UPDATE. Nested JSON values are preserved in snapshots and recovered data but are not directly edited with SQL. Links are confirmed single-column key mappings, not guessed business rules.
- Each workspace uses generated SQL identifiers and bound values. An access key is stored in the current browser, with at most 20 server workspaces per key. Export evidence and recovered data before clearing site data. This is an academic localhost prototype, not an enterprise IAM/encryption/backup system.
- Exact recovery applies to the captured snapshot. Pre-existing errors remain unless corrected separately. Without a snapshot or earlier backup, no recovery engine can reconstruct arbitrary missing information.
- Risk is an explainable deterministic assessment based on operation, key usage, affected/linked records and modeled constraints. It is not a calibrated probability of business loss.
- Browser-offline HTML is a distinct IndexedDB mode, not the SQLite server. PostgreSQL business compensation is an optional, domain-specific simulator.

## Verification

Run:
```powershell
cd backend
python -m pytest -q
cd ../frontend
npm test
npm run build
```

The source includes uploaded-workspace integration tests that operate on actual SQLite
files: deletion/update, multilevel dependencies, finance-style duplicate rows,
weather numeric/blank filters, typed nested values, access isolation, unsafe-plan
rejection, concurrent incident prevention, restart persistence, corrupted snapshot
rejection and end-to-end plan exchange with the actual frontend CSV/JSON parser.
The Excel workbook reader has dedicated frontend tests. See **submission-test-evidence.md**
for the measured results of this submission. No production-system or arbitrary
organization-wide recovery guarantees are claimed.
