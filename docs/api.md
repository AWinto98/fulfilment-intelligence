# Fulfilment operations API

The service exposes completed morning snapshots and their original deadline and milestone rankings. It can also explain the frozen v1 model on its own scoring dates. The model never changes the SQL queue. All methods are read-only. The original daily re-entry policy still applies. The once-per-order experiment remains a [pilot recommendation](../reports/advanced-model-card.md).

## Start with the synthetic demo

Run from the repository root using Python 3.12 and uv. FastAPI, Uvicorn, Pydantic and psycopg are already pinned in the original environment. The separate TestClient installation preserves the v1 model's lockfile checksum. Repeat the pip step after a fresh sync.

```sh
uv sync --locked
uv pip install -r requirements-api.txt -r requirements-api-test.txt
export PYTHONPATH="$PWD/src"
.venv/bin/python -m fulfilment.api.prepare --demo --sqlite artifacts/api/demo.sqlite
scripts/api.sh
```

Preparation creates a new file and refuses to overwrite an existing one. Skip preparation for an existing demo. Uvicorn binds only to 127.0.0.1 and defaults to port 8000. Set API_PORT to change the port. This is a local, unauthenticated service. Keep it off shared networks. No browser assets, external AI calls or credentials are required for the demo.

Try these from another terminal.

```sh
base=http://127.0.0.1:8000
morning='run_id=demo&cutoff=2018-05-01T09:00:00'
curl -s "$base/ready"
curl -s "$base/v1/runs"
curl -s "$base/v1/mornings?run_id=demo"
curl -s "$base/v1/summary?$morning"
curl -s "$base/v1/queue?$morning&strategy=milestone&capacity=120&offset=100&limit=10"
curl -s "$base/v1/orders/order-001?$morning"
curl -s "$base/v1/sellers/seller-a?$morning"
curl -s "$base/v1/orders/order-001/explanation?$morning"
curl -s "$base/v1/capacity-comparison?$morning&capacity=60"
```

The default summary is

```json
{"run_id":"demo","cutoff":"2018-05-01T09:00:00","strategy":"deadline","capacity":100,"eligible":120,"selected":100,"baseline_capacity":100,"scenario":false}
```

The 60-slot comparison is

```json
{"run_id":"demo","cutoff":"2018-05-01T09:00:00","eligible":120,"baseline_capacity":100,"capacity":60,"selected_per_strategy":60,"shared_orders":0,"deadline_only":60,"milestone_only":60,"scenario":true,"measurement":"queue_membership"}
```

## Contract

Use GET. The OpenAPI schema is at `/openapi.json`. A morning requires a matching run_id and ISO cutoff in dataset wall time, exactly YYYY-MM-DDTHH:MM:SS with no timezone suffix. Identifiers are 1–128 letters, digits, underscores, hyphens or dots and cannot start with a dot. Capacity defaults to 100 and accepts 1–500. Strategy defaults to deadline and also accepts milestone. Page offsets start at zero, with up to 100 rows per request and 50 by default.

| Route | Inputs | Result |
|---|---|---|
| /health | None | Process is responsive |
| /ready | None | Operational store is readable and has an imported morning |
| /v1/runs | offset, limit | Run, source fingerprint, feature hash, canonical capacity and re-entry policy |
| /v1/mornings | run_id, offset, limit | Cutoffs in ascending order including empty mornings and eligible counts |
| /v1/summary | Morning, strategy, capacity | Eligible and selected counts with a scenario flag |
| /v1/queue | Morning, strategy, capacity, offset, limit | Stable full-rank page with snapshot evidence, SQL reasons and actions |
| /v1/orders/{order_id} | Morning, strategy | One eligible order even outside the selected top K |
| /v1/sellers/{seller_id} | Morning | History sample, rate in fractions and number of eligible orders represented |
| /v1/orders/{order_id}/explanation | Morning, strategy | TreeSHAP factors or a deterministic SQL fallback |
| /v1/capacity-comparison | Morning, capacity | Overlap and differences between the two top-K sets |

Selected means min(capacity, eligible), independent of pagination. A scenario takes the top K from each complete ranking without updating the run. Comparison measures membership only. Retrospective delivery labels and performance reports are unavailable through the API. Ages and time remaining are hours. A missing scan records what was observable by the cutoff. It cannot prove the event never occurred.

Seller lookup covers only the representative seller recorded by the [simulation](simulation.md) on at least one eligible order that morning. The endpoint cannot reconstruct every link for a multi-seller order. Below 20 observed deliveries it returns a null seller late share and explains the market fallback. Model evidence is available only for the matching run, feature snapshot, schema and version. A missing explanation gives HTTP 200 with status unavailable, no factors and the SQL reason. The demo exercises that path. Model log-odds contributions are separate from milestone points.

Unknown identifiers and absent mornings return 404. Invalid parameters return 422. Missing operational storage, inconsistent evidence or database outages return 503. Errors carry code, message and request_id. Every response sets X-Request-ID, Server-Timing and Cache-Control: no-store. The startup script disables access logs. The application logs the route template, generated request ID, status and duration without query values, order IDs or database errors.

## Private replay from the saved SQL exports

Use a completed [simulation](simulation.md) with run_id.txt and code.sha256. Set RUN to that directory and choose a new SQLite file. The loader checks the manifest, point-in-time constraints, complete rankings and original queue membership. It derives actions and reasons beyond rank 100 using the frozen rules. Eligibility based on delivery closure comes from the original SQL export. The importer never reads receipt labels or final statuses.

```sh
export PYTHONPATH="$PWD/src" API_BACKEND=sqlite
export API_SQLITE=artifacts/api/replay.sqlite
.venv/bin/python -m fulfilment.api.prepare --run "$RUN" --sqlite "$API_SQLITE"
export API_EXPLANATIONS=artifacts/ml/explanations-v1
.venv/bin/python scripts/check_api.py "$RUN" --explanations
scripts/api.sh
```

Omit API_EXPLANATIONS and --explanations if the [matching private cache](explanations.md) is absent. API_MODEL defaults to artifacts/ml/v1. Load only trusted model artifacts. The explanation check uses the original v1 scored period. The API opens SQLite with mode=ro and query_only. The loader is separate and never runs at server startup.

## PostgreSQL 17 setup

Use a local database with a separate administrator and a fresh dedicated login. Use libpq settings or a local password file. The administrator applies the migration and loads the run. The reader setup intentionally rejects existing login names. The SQL creates no password. Use the server's provisioned local authentication before connecting as the new login. Run reader.sql only once per new login.

```sh
export PGDATABASE=fulfilment PYTHONPATH="$PWD/src"
psql -X -v ON_ERROR_STOP=1 -f sql/08_api/migrate.sql
psql -X -v reader_login=fulfilment_api -f sql/08_api/reader.sql
.venv/bin/python -m fulfilment.api.prepare --run "$RUN" --postgres
export API_BACKEND=postgres PGUSER=fulfilment_api
.venv/bin/python scripts/check_api.py "$RUN"
scripts/api.sh
```

The owner imports into api_data within one transaction. Each HTTP operation opens a short read-only repeatable-read transaction, assumes fulfilment_reader and uses the api views with a three-second statement timeout. The role has SELECT on four operational views. The importer and read service must use separate credentials. The simulation schemas and outcome tables stay outside the service. The migration refuses an existing reader group with elevated attributes or protected schema access. Use a separate database if local PUBLIC grants conflict with that boundary.

## Verification

```sh
.venv/bin/python -m pytest -q tests/api
scripts/test_api_postgres.sh
```

The second command requires local PostgreSQL 17 binaries on PATH or PGBIN, permission for shared memory, and Unix sockets. It initialises a temporary cluster under .local with TCP disabled, creates synthetic data, checks restricted operations and query plans, then tests psycopg COPY and reads through the API before cleanup. It never uses an existing database. The optional cluster test is skipped in the normal pytest run.

For this build, the in-process FastAPI client reconciled all 91,000 selections on 455 mornings against the exported SQL queues. The SQLite mirror contains 1,028,113 snapshots and 2,056,226 ranking rows. SQLite plans used indexed rank, order and seller lookups. The sandbox blocked native PostgreSQL shared memory and socket access and prevented localhost binding. Live PostgreSQL grants, its plans and network serving still need verification.

Phase 7 can call Service with Scope, Selection and Page objects directly. Use the same run and cutoff for every lookup in a briefing. Keep outcome reports outside that interface.
