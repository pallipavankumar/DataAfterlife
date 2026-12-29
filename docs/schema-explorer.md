# Schema explorer

## Demonstrate in a minute

Open `artifacts/DataAfterlife_Schema_Explorer.html` in Chrome or Edge. This viewer
contains a snapshot discovered from nine empty SQLite tables. No server is needed.

1. Start with **orders**. Its two outgoing arrows point to customers and warehouses.
   Each incoming arrow comes from a table with a foreign key to orders.
2. Open **Impact**. Three tables reference orders directly. Returns depend on
   order_items, while refunds depend on payments. This is a list of dependencies to
   inspect before a change. It does not predict how many rows a change would affect.
3. Select **returns** and open **Key mappings**. The two columns order_id and sku
   form one foreign key to order_items. Click the connected table to explore it.
4. Search by column or table. Export JSON, then use **Open schema JSON** in the
   standalone viewer to reopen the map locally. A schema may contain confidential
   names. Review the file before sharing it.

## Inspect a live source

If the API is already running, stop it in its own terminal before restarting it.
On the existing system Python installation, use the following commands.

```powershell
Set-Location D:\IDB
.\start.ps1 -UseSystemPython
```

An initialized virtual environment can use `.\start.ps1` instead. Open
http://127.0.0.1:8000/dashboard/#schema and hard-refresh the tab. Select **Live
databases**, connect with the local demo admin token and select one source.
**Discover schema** reads only catalog metadata. Use **Scan again** after changing
a schema. Project PostgreSQL stores need Docker running. SQLite discovery does
not depend on those four stores. The API still requires the existing local demo
configuration for admin authorization. Use `-ApiOnly` to start without workers.

## Add a source

Create `schema-sources.json` beside `start.ps1`. Copy only the desired entries from
`schema-sources.example.json`. The example contains placeholders. The optional
file is ignored by Git and excluded from the distribution. **Reload sources** reads
changes to profiles. Choose unique lowercase aliases starting with a letter.
The four project aliases order, inventory, payment and control are reserved.

The smallest working profile for an existing file looks like this.

```json
{
  "shop": {
    "engine": "sqlite",
    "file": "D:/data/shop.sqlite"
  }
}
```

Use a trusted, existing local .sqlite, .sqlite3 or .db file. Relative paths
resolve from the project root. SQLite opens it with mode=ro and query_only.
An absent database will not be created. The viewer does not accept uploaded
database files or arbitrary paths from the browser.

For PostgreSQL, specify the desired database and schema (default public). For
MySQL the database is the schema. Use a dedicated account restricted to the
metadata it needs. Supply the account password using the environment variable
named in password_env or in the local .env file. Names must start with DA_SOURCE_.
Never put credentials into the JSON file or browser. For a host other than
localhost, 127.0.0.1 or ::1, provide ca_file pointing to a trusted CA certificate
bundle on the API machine. Remote connections use certificate and hostname
verification. Ensure that the configured DB host matches its certificate.

PostgreSQL uses the existing psycopg2 driver. For MySQL, install the optional
driver with the same Python interpreter as the API, then restart the API.

```powershell
python -m pip install -r .\backend\requirements-mysql.txt
```

## Scope and checks

The admin endpoints are GET /api/v1/admin/schema-sources and
GET /api/v1/admin/schema-sources/{source}/schema. They require X-Admin-Token.
External connections are disposed after the scan and do not enter the checkout
worker or recovery planner. The API accepts no custom SQL. The response contains
table and column names, types, declared nullability, primary keys and foreign keys.
Table contents, comments, connection details and column defaults are omitted.

Each map covers one schema, up to 200 visible tables, 5000 columns and 2000
foreign keys. Edges point from referencing table to referenced table. External
targets are marked and excluded from transitive traversal. The map groups links
between the same pair and pages through high-degree nodes. The Impact traversal
visits each visible dependent once, even when the schema contains cycles.
The graph cannot infer relationships enforced only by application code. SQLite
nullability reflects its declared NOT NULL metadata. Offline import accepts
DataAfterlife schema JSON files up to 5 MB.

To rebuild the example run `python -m app.schema_example` under backend. Run
`npm.cmd run build`, `npm.cmd test` and `node offline.mjs --schema` under frontend.
The backend suite includes a temporary SQLite database test, read-only transaction
contract tests and a PostgreSQL integration test enabled with DA_INTEGRATION=1.
The saved research benchmark predates the explorer and measures checkout recovery.

