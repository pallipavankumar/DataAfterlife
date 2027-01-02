# DataAfterlife student guide

## Open the project

- Student project: double-click `Run_DataAfterlife_Student.cmd` in the project folder (no Docker). For the optional four-store PostgreSQL demonstration use `Run_DataAfterlife.cmd`. Open http://127.0.0.1:8000/dashboard/#home. Leave the server window open.
- Offline workspace: double-click `artifacts/DataAfterlife_Recovery_Workspace.html` in a modern Chrome or Edge browser. It contains Home, My data, Recovery lab and examples. The live database button needs the server. Browser policies may restrict local database storage in standalone HTML; use the localhost dashboard for the verified recovery lab.

## Working recovery lab (recommended first demonstration)

1. Open **Recovery lab** → **Create campus database**. The local API commits eight records in three actual SQLite tables and an independent snapshot (offline HTML uses IndexedDB instead). No changes to PostgreSQL or original files.
2. Inspect the dependency graph. Deleting student S01 affects two enrolments and indirectly two result records. Confirm **Create controlled incident**. The lab intentionally permits the modeled fault inside its isolated database only.
3. Observe seven current records, one missing record, two broken references and the changed actual student table. Refresh the page: the incident is still open.
4. Click **Recover and verify**. The database restores missing or modified records from the snapshot, verifies every record and value in the same transaction, and records the audit trail. Eight records and zero broken references are restored for this clean campus example.
5. Export evidence, the current table (CSV where possible), or the full database (JSON). Use **Saved workspaces** to reopen the lab in the same browser profile. The server stores workspaces on disk; clearing browser site data loses the access key, so export important data first. Offline IndexedDB data is removed if browser site storage is cleared. Up to 20 saved workspaces are supported.

For a real file, upload it in **My data**, confirm any relationships, choose **Test a change**, run the guided preview, and click **Open recovery lab**. The lab uses internal record identities, so exact duplicate rows are retained separately. Recovery restores the snapshot state, including any pre-existing data quality problems; it does not invent missing values, infer undeclared constraints, or recover records lost before the snapshot.

## A five-minute demonstration

1. Open **My data** and select **Load campus example**. There are three tables and nine records. The students table has one missing score.
2. Open **View records** and filter **With blanks**. Search the names and IDs if needed.
3. Open **Dependencies**. Select the enrolments node. The known example links are already mapped. Three enrolments reference an existing student and one does not. For real imports, confirm the proposed links or add relationships manually.
4. Return to the students table. Open **Test a change**. The guided form defaults to deleting student S01. Click **Preview impact**. The result finds one directly matched student, two linked enrolments and two linked results. The restrictive reference check blocks the simulated change. No real data has been changed. Open **SQL editor** or **Risk & advice** to explain technical details if requested.
5. Open **Recover records**, keep the students table and select **Use sample backup**. One student is missing and one score changed. The recovered copy adds the missing student, so there are four records. Select the revert-edits checkbox only if restoring the modified value is intentional. Export CSV or JSON. JSON preserves exact value types.
6. Open **Advanced tools > Practice demo** for the order, stock and payment recovery case. Inspect the example graph, compare plans and replay the outcome. For a live fault and approval exercise, open the live database lab or the **Faculty walkthrough**.

## Use your own data

Load CSV, Excel (.xlsx), JSON, JSON Lines or TSV from any domain. Choose related files together. The five steps guide you through inspection and simulation. Backup recovery requires the same column names, a stable unique identifier and an earlier copy. File analysis is browser-local and temporary. Clear or reload removes imported state; switching navigation pages preserves it within the tab.

The original files stay unchanged. The preview covers the selected keys and confirmed relationships. It cannot know undeclared database policies or restore values from a backup that does not exist. CSV exports neutralize formula-looking text; spreadsheets may reformat identifiers, so use the JSON copy for exact values.

## Advanced features

The advanced menu preserves the existing schema explorer, SQL example, live incident recovery, approvals, checkouts, dependency explorer, fault lab, predictions, audit and experiments. The live database lab and protected operations require the existing local API and database setup. Tokens are needed only for authenticated operations. The offline workspace uses samples for database scenarios. 

