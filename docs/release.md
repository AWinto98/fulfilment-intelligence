# Local release 12-rc.3

Run the React workspace against a disposable synthetic database. All services bind to loopback on the native path. The default demo uses no hosted endpoint, live model, mail sender or telemetry collector. For the PostgreSQL stack and optional local tracking profiles, see the [Compose guide](compose.md).

## First start

Use a fresh checkout as an ordinary user. The tested machine ran macOS on Apple silicon, Python 3.12.16, uv 0.13.7, Node 26.13.1, npm 11.20.0 and Make. Use a POSIX shell with Bash and Python 3.12. The first install needs package registry access or a populated uv and npm cache. The demo itself works offline.

```sh
make setup-demo
make demo
```

Open [the synthetic workspace](http://127.0.0.1:5173/). Look for **Synthetic demo** and 100 of 120 orders on 1 May at 09:00. The demo has 100 missing scans and 80 orders in common across rules. Generate the briefing, open the risk queue, set capacity to 50 and check that the overlap falls to zero. Reset to 100, choose Milestones, open O1, check policy and inspect its seller. The observed late share rises by five percentage points. Drafts require review and stay local. [Full walkthrough](react.md).

Use Ctrl+C or run `make stop` in another terminal in this checkout. The supervisor waits for its own processes and removes its temporary database. Repeated stops are harmless. Leave any other running API alone. To avoid an occupied port use `WEB_PORT=5180 DEMO_PORT=8022 make demo`. [Example settings](../.env.example) are shell variables, never automatically sourced.

The [Streamlit alternative](application.md) remains available via `scripts/ui.sh` on port 8501. It uses a separate persistent synthetic store. Ctrl+C stops that launcher independently.

## Full verification

Install PostgreSQL 17 server and client tools, shasum, an OpenMP runtime for ML (libomp on this Mac), and Google Chrome. The PostgreSQL server does not need to be running. Put its bin directory on PATH or set PGBIN. The tested server was 17.12. The full setup adds the existing frozen modelling dependencies. Run from the project root.

```sh
make setup
make verify
```

| Command | Evidence required |
| --- | --- |
| `make manifest` | [Release metadata](../release.json) agrees with the checked-out SQL, model code, prompt versions, policy corpus and index, evaluation, API, workspace, container and lockfiles. |
| `make frontend` | Strict TypeScript passes and the React bundle builds locally. |
| `make sql` | A private socket-only PostgreSQL cluster loads 4 orders, 5 items and 2 sellers twice. Staging and queue assertions pass. Two mornings yield seven eligible snapshots. A restore reproduces raw rows, eight exports and API reader rows. A separate cluster tests the API migration, grants, plans, import and HTTP requests. |
| `make test` | Python unit and integration suite including fixture-based ML, redaction, private-path exclusions and failures. Two real-data checks are opt-in. The dedicated API and vector tests run separately under the SQL target when available. The installed OpenAI SDK check is optional. |
| `make evaluation` | Replay 30 development and 90 frozen synthetic cases. The test aggregate must match [evaluation.json](../reports/evaluation.json) byte for byte. Request IDs and timing can vary. |
| `make smoke` | Start fresh demo services on available loopback ports. Check API health, readiness, source mode and report integrity. Walk all five React pages in Chrome, shut down, restart on the same ports, repeat the walkthrough and compare both top-100 queues. |

The SQL check creates and removes only its own temporary clusters. It clears inherited connection settings, runs without TCP and requires a non-root user. Runtime logs stay in ignored `artifacts/release/`. Each benchmark has its own directory in `artifacts/evals/`. Keep raw traces and generated data private. To deliberately exercise the two separately provisioned historical inputs, use `FULFILMENT_PRIVATE_TESTS=1 .venv/bin/python -m pytest -q tests/api/test_load.py::test_import_real_morning tests/ml/test_geography.py::test_real_data_smoke_uses_pre_2018_orders_only` in a trusted checkout.

## Architecture and health

```mermaid
flowchart LR
  Fixture[Synthetic fixture] --> SQLite[(Temporary SQLite)]
  Olist[Optional local Olist files] --> PG[(PostgreSQL)]
  PG --> SQL[09:00 snapshots and SQL rankings]
  SQL --> Store[(Private replay or API views)]
  SQL --> ML[Frozen model and explanations]
  SQLite --> API[Read-only FastAPI]
  Store --> API
  ML --> API
  API --> Gateway[Local workspace gateway]
  API --> Streamlit
  Policy[Demo policies and offline tools] --> Gateway
  Gateway --> React
  Reports[Reviewed retrospective aggregates] --> React
```

- API `http://127.0.0.1:8021/health` probes the process. API `/ready` checks that the operational relations are readable and a morning exists.
- Gateway `http://127.0.0.1:5173/ready` checks the three frontend assets and validates one default snapshot from each configured service. HTTP 503 means the workspace is not ready. A missing or changed evaluation report is marked unavailable separately. The release walkthrough requires the reviewed report. A successful probe does not certify all historical mornings.
- The API and gateway generate their own request IDs. Gateway logs contain a fixed route category, status, duration in milliseconds, cumulative request count, error fraction and fallback count. Errors include HTTP 4xx and 5xx. Partial answers, clarification and unavailable explanations contribute to fallbacks. Counts restart with each process. No request body, credentials, query parameters, raw identifiers or generated text are needed for these logs.
- Dependencies are split between the frozen [ML lock](../uv.lock), [application pins](../requirements-release.txt) and [npm lock](../frontend/package-lock.json). The release manifest hashes sorted path-to-digest maps. For intentional upgrades review `PYTHONPATH=src:. .venv/bin/python scripts/release_manifest.py --print`, version the candidate, rerun checks and preserve the prior release. Never replace the frozen evaluation manifest to make a changed benchmark pass.

## Optional historical workflow

The quick demo needs none of these steps. The four-order SQL test fixture, three-morning UI demo and historical Olist data are separate inputs.

1. Read the [data terms and load guide](../data/README.md). Keep the original CSVs local. In a dedicated database, use a loader role that can create the schemas. Keep credentials in local libpq configuration. Never point the synthetic loader at a working historical database.
2. Use the owner commands below only with a **fresh** database and the reviewed original batch. Staging reconciles the order grain. The snapshot stage masks future events, constructs seller history and ranks both rules. The date range is 3 April 2017 to 1 July 2018 inclusive. Set RUN to the new directory printed by the simulator.
3. For a durable PostgreSQL service follow [API role creation and import](api.md#postgresql-17-setup). An administrator applies the API migration, creates a dedicated reader login once and imports the verified run. Only the reader should serve requests. The API uses the restricted fulfilment_reader role and read-only transactions. Alternatively prepare [a new SQLite replay](api.md#private-replay-from-the-saved-sql-exports).
4. For optional model factors, follow [training and scoring](modelling.md) and [explanation checks](explanations.md). Use a trusted candidate, its matching feature export and the same dependency lock. Verify the cache and run together with `.venv/bin/python scripts/check_api.py "$RUN" --explanations` using the documented API environment. The SQL queue works without these files. No model binary ships with this release.
5. Demo procedure lookup builds the versioned 512-dimensional in-memory index on demand. Run `PYTHONPATH=src:. .venv/bin/python scripts/check_retrieval.py` to check it. For optional pgvector, install the extension for your PostgreSQL version, then follow the [migration, rebuild and parity checks](retrieval.md#optional-postgresql-check) in a separate database. The SQL verifier detects extension availability.
6. Run the historical reader and demo API on separate ports. Use [external mode](react.md#include-a-historical-run) to show both. Leave original records, database dumps, model binaries and credentials out of the frontend and repository.

```sh
export PGDATABASE=fulfilment_history
createdb "$PGDATABASE" && scripts/load_data.sh data/raw && \
  psql -X -v ON_ERROR_STOP=1 -f sql/02_staging/build.sql && scripts/simulate.sh
```

## Recovery

| Problem | Recovery procedure |
| --- | --- |
| Failed import | Stop the import, inspect fixture counts and source fingerprint, then check the raw manifest. A failed loader transaction keeps the prior batch. A failed staging build cannot undo an already committed load. Rebuild staging and regenerate dependent runs before resuming. |
| Stale run, cache or model | Keep the incompatible files isolated. Restart without API_EXPLANATIONS for SQL-only use. Restore the complete compatible model and cache pair or rebuild into new directories. Reconcile the matching run before enabling explanations. |
| Migration error | Stop the affected service, preserve the error and check whether the transaction rolled back. Restore the last known compatible dump into a fresh database. Check grants and rerun staging, replay and API checks before switching the reader. |
| Provider or collector outage | Keep scripted offline mode. Treat a partial response as a request for human review. Inspect the underlying queue and citations. No automatic external failover or sending is configured. |
| Broken build | Stop the demo. Use a separate checkout of the last verified revision with its own environment and matching artifacts. Run setup and verification before switching back. The prior React launcher is documented in [react.md](react.md). |

For a manual rehearsal on a trusted database, use the same PostgreSQL cluster so required roles already exist. Use a unique backup name, an unused target and owner credentials. On a different server provision roles separately. Database dumps exclude cluster-wide roles.

```sh
umask 077
backup=$(mktemp -d) && pg_dump -Fc -f "$backup/source.dump" "$PGDATABASE" &&
  createdb -T template0 fulfilment_restore_check &&
  pg_restore --single-transaction --exit-on-error -d fulfilment_restore_check "$backup/source.dump"
```

Keep the dump protected. Compare the restored source fingerprint, row counts, staging checks and replay exports with the source before any cutover. The automatic `make sql` rehearsal performs these comparisons in disposable databases. It never resets the working database.

## Docker option

Verified with Docker Desktop 4.103.0 on Apple Silicon (Linux ARM64 containers). The React and Streamlit browser checks passed with a synthetic SQLite volume. Recreating the containers preserved the database and reproduced both native top-100 queues. The [Compose stack](compose.md) verifies the PostgreSQL path against a dedicated synthetic database. Version tags are pinned but may still change upstream. The image excludes private records, model binaries and the training environment. It runs as UID 10001. The frontend builds in a separate Node stage. Inspect the literal allowlist before building and publish only the UI on localhost.

```sh
python3 scripts/container-context.py && docker build -t fulfilment:12-rc.3 .
docker volume create fulfilment-demo
docker run --rm -v fulfilment-demo:/data fulfilment:12-rc.3 prepare-demo
docker run -d --name fulfilment-api -p 127.0.0.1:5183:5173 \
  -v fulfilment-demo:/data:ro fulfilment:12-rc.3 api
docker run -d --name fulfilment-web --network container:fulfilment-api fulfilment:12-rc.3 web
curl --retry 15 --retry-all-errors --retry-delay 1 -fsS http://127.0.0.1:5183/ready
```

Open [the Docker demo](http://127.0.0.1:5183/) when the probe reports ready. The native demo can stay on port 5173. The web process shares the API network namespace so the operations API stays on loopback. For Streamlit, publish `-p 127.0.0.1:8513:8501` on the API container and run the UI command with `streamlit` in place of `web`. Visit port 8513 and check `/_stcore/health` there.

To stop and remove these two containers while retaining the synthetic SQLite database, run the following commands.

```sh
docker stop fulfilment-web && docker stop fulfilment-api
docker rm fulfilment-web fulfilment-api
```

To restart, repeat both `docker run -d` commands and the readiness check. Prepare the volume only once. The loader refuses to overwrite an existing database.

For a separately provisioned PostgreSQL reader, the API accepts API_BACKEND=postgres and libpq settings. Supply a reachable local database via a mounted socket or configured private network and inject credentials at runtime. The container UI commands default to synthetic mode. Use the native workflow for historical review. No Compose services are required.

## Distribution limits

Keep this build on the local machine. Before hosting, use only approved synthetic content, add authentication and per-user access controls, TLS, rate limits, secret management, a retention policy and tested recovery. Any live AI use needs explicit approval, a spending ceiling and usage monitoring. No measured result establishes that a follow-up would have prevented late delivery.
