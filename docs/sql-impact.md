# SQL impact analyzer

## A two-minute demonstration

Open `artifacts/DataAfterlife_SQL_Impact.html` in Chrome or Edge, or open
http://127.0.0.1:8000/dashboard/#sql in the existing dashboard. The four examples
run entirely in the browser. The offline file includes its own assets.

1. Choose **Referenced order**. Deleting order 1001 matches one synthetic order.
   Three records reference it directly. A return and a refund are two more records
   to review through the order item and payment. Click a graph node to inspect its
   keys. The INR 1,999 balance comes from INR 2,499 captured less INR 500 refunded.
   It describes linked payments and does not represent expected loss.
2. Select **Risk & advice**. The score of 90 combines deletion (25), linked rows
   (15), outstanding linked payment (10) and constraint failure (40). The three
   broken references block this simulated deletion.
3. Choose **Paid cancellation**. Changing the order status preserves all keys.
   Two business checks flag the outstanding payment and existing shipment.
   **Row preview** shows the requested change. Nothing is committed.
4. Contrast **Tracking update**, which passes the modeled checks, with **All orders**,
   which omits WHERE. Edit the SQL and use **Analyze impact** or Ctrl+Enter to
   run again. Every run starts from the same original sample.
5. Open **Schema explorer**, select a table from an authorized source and click
   **Analyze SQL**. Complete the filter and inspect the structural dependencies.
   The standalone analyzer also accepts DataAfterlife schema JSON exports up to 5 MB.
   The JSON report contains parsed literal values and identifiers. Review it before
   sharing. Only a schema export can be reimported as a schema.

## Supported input

One UPDATE with literal assignments or DELETE FROM statement, optionally schema
qualified, with an optional terminal semicolon. WHERE supports AND comparisons
(=, !=, <>, <, <=, >, >=), IS NULL and IS NOT NULL. Values can be whole numbers,
single-quoted strings with doubled apostrophes, or NULL. Use double quotes or
backticks for exact identifiers. Unquoted identifiers must resolve unambiguously
without regard to case. The review grammar omits expressions, comments, joins,
OR, subqueries, multiple statements and DDL. Limit 4,096 characters.

## How to read the results

The SQL page includes synthetic shop rows. For row-level simulations on CSV,
Excel and JSON files, use [Analyze data](analyze-data.md) and confirm the links.
That workspace also accepts decimal literals for numeric columns and checks
selected keys and relationships. The shop rules below apply only to the demo.

The analyzer interprets a limited
grammar on cloned objects. It never sends proposed SQL to an API or a database.
It checks required fields, primary keys and restrictive foreign keys against the
proposed state. If those checks pass, selected order, payment, refund, quantity
and shipping rules are checked. Trigger behavior, cascades, collations, type
coercion, locking and concurrent changes are outside this model.

Impact arrows lead from a referenced table to its dependents. They show the
direction of review, which is the reverse of the foreign key arrows in Schema
Explorer. For updates the graph also shows related records whose keys would
remain intact. Counts describe the starting state. Only the matched rows are
proposed for change. Payment context deduplicates linked orders. An imported
schema has no row values, so its row counts, outcomes and balances stay unknown.

## Scoring

The transparent review score is a heuristic, separate from the recovery risk
model. It is capped at 100. Low is below 35, medium is 35–69 and high is 70–100.
These thresholds do not authorize any action or estimate probability.

| Factor | Points |
| --- | ---: |
| Delete or update | 25 or 10 |
| Missing WHERE, or a filter without equality on every primary key column | 35 or 10 |
| Key reassignment | 20 |
| Additional matched rows in the sample | 5 each, maximum 15 |
| Linked sample rows | 3 each, maximum 15 |
| Positive net linked payments | 10 |
| Constraint violation or business conflict | 40 or 30 |
| Metadata only, in place of row factors | 15 + 4 per dependent table, maximum 35 |

## Developer checks

From frontend run `npm.cmd test`, `npm.cmd run build` and `node offline.mjs --sql`.
The reference test uses Node 22.20's built-in SQLite module. Only fixed test
statements run against an in-memory database created from the original shop
schema. No database driver is included in the browser analyzer. The separate
saved benchmark covers checkout recovery and provides no validation of these
review weights.
