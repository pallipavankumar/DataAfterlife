# Analyze data from files

Open `artifacts/DataAfterlife_Student.html` in a current Chrome or Edge browser and choose **My data**. It works offline with no Docker, login or server. If you run the full dashboard, select [My data](http://127.0.0.1:8000/dashboard/#datasets).

Choose files or drag them onto the page. Select related tables together. The file contents stay in the browser tab during inspection. Choosing Open recovery lab on the running dashboard sends the selected dataset to your own local SQLite server; nothing is sent to a remote service. Clear, Replace files or reloading discards the current analysis. Moving between navigation pages in the student workspace keeps it in memory. Export results first and handle the downloads as private data.

## Three short demonstrations

The landing page offers three files from `datasets/file-examples`. Click a filename to try it without a file picker. Click **Clear** between demonstrations.

| File | Try this | Expected result |
| --- | --- | --- |
| Students.csv | Click the missing cells warning. Then select **Recover records** and **Use sample backup**. | Kiran has a blank mark. Student 104 is missing, 102 changed, 103 is new and 101 is unchanged. The recovered copy has four records and keeps 102's current mark unless you opt to revert edits. |
| Weather.xlsx | Open **Dependencies** and examine the known example link from Readings to Stations. Select Readings on the graph. | Three readings match. Record 4 references station 0007, absent from Stations. The third reading lacks a temperature. |
| Library.json | Select books, open **Test a change** and preview the proposed deletion of B001. The known example links are already mapped. | The graph shows one matched book, one linked loan and one linked return. Removing the book would break a loan reference. The preview does not execute SQL. Open the recovery lab to apply a real isolated database incident. |

## Preparing your own files

- Use a rectangular CSV or TSV with a unique header for each column. Pick a delimiter manually if automatic detection is wrong. Text files support UTF-8 and BOM-marked UTF-16. Quote text containing the delimiter, quotes or line breaks.
- Use ordinary unencrypted Excel .xlsx workbooks with one table per visible worksheet, starting in column A. Put the header first. Skip title rows, merged headings and footer totals. Save .xls as .xlsx. The reader uses cached results and never runs formulas, macros or external links. Save identifiers as text to preserve leading zeros. Basic date and zero-padding formats are recognized. Custom formatting may differ from Excel.
- Use a JSON record, an array of records, JSON Lines, or a JSON object mapping table names to arrays of records. For example, `{"teams":[{"id":"A"}],"members":[{"id":1,"team_id":"A"}]}`. Missing fields become null. Nested objects and arrays remain in a single field. Use scalar keys and quote long identifiers.
- Supply at least one record in each table. Give every table a distinct name. The importer uses file stems, worksheet names or named JSON arrays. Each load supports 16 files and 16 tables, 12 MB total, 100,000 records, 600,000 cells and 250 columns per table. Workbook XML read by the importer is limited to 40 MB and expanded cell text to 20 million characters.

## Interpreting results

**Check data** infers column types. Completeness measures nonblank cells. Nulls, empty strings and whitespace count as blank. Zero and false count as values. Numbers use browser floating-point arithmetic. The unusual value check uses 1.5 times the interquartile range outside the first and third quartiles, with at least eight numbers and positive quartile spread. Investigate these values before changing them.

**View records** shows 20 rows per page. Record numbers start at 1 after the header and exclude skipped blank lines. The duplicate filter shows additional copies after the first exact match. Exporting without duplicates keeps the first copy. Repeated events may be legitimate.

**Dependencies** suggests links based on key names and overlap. Confirm a link only when the columns mean the same thing. You can map other columns manually. Each parent key must be unique and complete. Matching uses exact text representations and skips blank child references. A graph edge describes the mapping you confirmed. Each table's unmatched count covers its outgoing links.

**Test a change** provides a guided form or SQL editor and simulates a single UPDATE or DELETE on the original rows and traces confirmed relationships. Numeric comparisons use numeric literals and text comparisons use quotes. Use IS NULL for blanks. The score is a review aid. It cannot infer your organization's policies, missing tables, triggers or cascading actions. Review any pre-existing unmatched counts.

**Open recovery lab** saves real relational tables and a committed snapshot on disk when the server is running. Apply the planned change to the copy, verify observed missing or changed rows, and recover from the snapshot with an exact SHA-256 check. The offline version uses browser IndexedDB instead.

**Recover records** compares the selected table with an earlier copy. Select the same stable, unique identifier in both versions and keep column names identical. Prefer the same format because non-key values are compared exactly, including types. Review deletions before exporting. The recovered JSON or CSV adds all missing records and preserves additions. JSON preserves exact value types, while CSV neutralizes formula-looking values and spreadsheet apps may reformat identifiers. The optional checkbox reverts all changed records. It cannot reconstruct a lost value without evidence. Exports contain records, without workbook styling or formulas. No original or connected database is modified.

## Development

From `frontend`, run `npm ci` if dependencies are absent, then `npm test`, `npm run build` and `node offline.mjs --student`. Keep the example files in the project when rebuilding.
