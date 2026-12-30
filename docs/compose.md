# Run the fulfilment demo with Docker Compose

From the repository root, with Docker Desktop running, use one command.

```sh
docker compose up --build -d --wait
```

Open [React](http://127.0.0.1:5183/) or [Streamlit](http://127.0.0.1:8513/). Both show the same invented orders. Try 1 May 2018 for 120 eligible orders and a 100-slot queue, 2 May for an empty morning or 1 April for a smaller comparison. Briefings use scripted responses. Historical review remains available through the [native workspace](react.md).

Docker builds the client and Python environment and supplies PostgreSQL. The first build needs network access for images and dependencies. No local Python, Node, PostgreSQL installation, API keys or Olist files are needed to run this demo. Use a recent Compose with `include`, health check start intervals and `--wait`. Tested on Apple Silicon with Docker Desktop 4.103.0 and Compose 5.8.1.

The native demo on 5173 can run alongside Compose. If the standalone Docker demo already uses 5183 or 8513, choose alternate host ports with `FULFILMENT_WEB_PORT=5193 FULFILMENT_STREAMLIT_PORT=8523 docker compose up --build -d --wait`. Keep those settings for later starts. Compose reads a local .env for interpolation. No host credential file is mounted.

## What starts

| Service | Purpose | Success signal |
| --- | --- | --- |
| db | PostgreSQL 17 with pgvector 0.8.1 and the named pgdata volume | Accepts TCP connections inside Docker |
| seed | Runs the API migration, enables vector and loads the synthetic fixture in one transaction | Exits with code 0 |
| api | FastAPI reads four views using a restricted login | Its internal readiness check finds an accessible run |
| web | React client and gateway | [Readiness](http://127.0.0.1:5183/ready) reports the demo, frontend and evaluation |
| streamlit | Five-page Streamlit app | [Health](http://127.0.0.1:8513/_stcore/health) returns ok |

Only the UIs publish host ports, both on loopback. They share the API network namespace. The database has a private Docker network and the seed job has no network interface beyond loopback. Only db and seed mount the administrative socket. The reader credential is generated inside Docker and kept in a separate named volume. The frontends never mount it. Anyone with Docker administrator access can read the volumes. Use this setup locally with synthetic data only.

The demo contains one run, three mornings, 130 candidate rows and 260 rankings. The database holds the API snapshots. It does not run the historical ingestion, modelling or replay pipeline. The extension is installed for local SQL work. The app still retrieves demo procedures in memory.

## Stop, restart and rebuild

```sh
docker compose ps -a
docker compose logs --tail 30 seed api web
docker compose down
docker compose up -d --wait
```

Ordinary down removes the containers and retains all named volumes. Use the first command in this guide again after changing code. Restarting verifies the migration fingerprint, stored rows, views and reader grants. A failed check stops setup without replacing existing rows. Inspect the seed logs and return to the matching checkout. If a new fixture or migration needs a clean database, use a new project name and unused ports, leaving the earlier volumes intact.

To roll back, run `docker compose down` from this checkout and use the [native workflow](release.md) or the previous release at commit `fee03ff`. Do not attach a previous version to an incompatible volume.

## Back up and verify a restore

These shell commands create a local archive and restore it into a new database in the same cluster so the existing roles are available. Use a fresh name each time. The archive excludes cluster roles, passwords and optional MLflow storage.

```sh
mkdir -p artifacts/backups
stamp=$(date +%Y%m%d%H%M%S)
archive="artifacts/backups/fulfilment-$stamp.dump"
restore="restore_$stamp"
docker compose exec -T db pg_dump -U postgres -Fc fulfilment > "$archive" &&
docker compose exec -T db createdb -U postgres "$restore" &&
docker compose exec -T db pg_restore -U postgres --exit-on-error -d "$restore" < "$archive" &&
docker compose exec -T db psql -U postgres -d "$restore" -Atc 'SELECT count(*) FROM api.rankings'
```

Expect 260. The API continues to read the original database. After inspection, remove only the new verification copy with `docker compose exec -T db dropdb -U postgres "$restore"` in that shell.

## Optional tracking tools

Start either service independently for local synthetic experiments. The [MLflow model review](mlflow.md) uses a separate local training database. The [Langfuse trace replay](langfuse.md) runs from the host and uses a loopback endpoint when export is enabled.

```sh
docker compose --profile mlflow up -d --wait mlflow
docker compose --profile traces up -d --wait traces
```

- [MLflow](http://127.0.0.1:5051/) persists SQLite metadata and uploaded artifacts in mlflow_data. Override the host port with COMPOSE_MLFLOW_PORT.
- [Jaeger](http://127.0.0.1:16686/) accepts OTLP gRPC on 4317 and HTTP on 4318. Its traces disappear on restart. Override with COMPOSE_JAEGER_PORT, COMPOSE_OTLP_GRPC_PORT and COMPOSE_OTLP_HTTP_PORT.

The tools share a separate bridge with localhost publication. This network permits outbound traffic. No external exporter is configured. Stop both tools with `docker compose --profile mlflow --profile traces stop mlflow traces`. To remove the entire stack while retaining named storage, use `docker compose --profile mlflow --profile traces down`.

## Disposable verification and cleanup

With the [native test environment](release.md) and Chrome installed, run `.venv/bin/python scripts/check_compose.py`. The script creates a random project with separate image, volumes and host ports. It intentionally fails a migration, checks rollback and startup gating, compares both queues with the native demo, exercises both dashboards, rejects excessive permissions and repeats the walkthrough after removing and recreating the containers. Expected errors appear during the negative tests.

The script removes its disposable volumes automatically. If interrupted, first identify the exact test name printed at startup and inspect it with `docker compose -p fulfilment-test-EXAMPLE ps -a`. **Only for that disposable test project**, replace the example name in `docker compose -p fulfilment-test-EXAMPLE down --volumes`. Omitting the project name risks deleting the working demo database and tracking storage.
