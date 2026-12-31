# Marketplace fulfilment triage

Which 100 orders should a marketplace operations team investigate each morning?

**Start with the earliest promised deliveries.** Across 91 mornings, this simple SQL rule flagged 49 more distinct late orders than XGBoost with the same median warning time. The milestone rule gave staff much more notice but caught far fewer late orders.

| Queue strategy | Distinct late orders flagged | Median warning |
| --- | ---: | ---: |
| Earliest deadline first | **1,640** | 39 hours |
| XGBoost | 1,591 | 39 hours |
| Fulfilment milestones | 405 | 183 hours |

The [historical comparison](reports/model-card.md) used the same 100 daily slots for each strategy. In a [separate eight-week test](reports/advanced-model-card.md), limiting each order to one initial investigation freed up slots and caught all 662 confirmed late orders, up from 650. That would also raise the workload from 2,067 to 5,600 distinct cases. A pilot would need to track follow-up work and measure how many delays staff could prevent.

[Run the demo](#run-the-local-demo) · [Read the operations memo](reports/decision.md) · [Explore the SQL](sql/)

![Synthetic morning workspace with 100 of 120 orders selected](reports/figures/react-workspace.png)

## How the queue works

- **PostgreSQL** reconstructs each morning from the [Olist dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). Ranking uses only information available by the cutoff.
- **Python, XGBoost and MLflow** compare risk models against the SQL rules. TreeSHAP shows which factors influenced individual scores.
- **FastAPI** serves the queue to [React](docs/react.md) and [Streamlit](docs/application.md). Staff can inspect an order, review cited policies and decide what to do next.

<details>
<summary>View the Streamlit dashboard</summary>

![Streamlit fulfilment workspace](reports/figures/workspace.png)

</details>

## Run the local demo

With Docker Desktop running, start PostgreSQL, FastAPI and both dashboards from the repository root.

```sh
docker compose up --build -d --wait
```

Open [React](http://127.0.0.1:5183/) or [Streamlit](http://127.0.0.1:8513/). Both use the same synthetic data and scripted responses. Stop with `docker compose down` to keep the database for next time. The [Compose guide](docs/compose.md) covers backups, optional tracking tools and a disposable recovery test.

### Native demo

For a lightweight SQLite demo on macOS or Linux, use Python 3.12, uv, Node.js, npm and Make.

```sh
make setup-demo
make demo
```

Open [the workspace](http://127.0.0.1:5173/). The offline demo uses invented orders and scripted AI responses. No Olist files, PostgreSQL server or API key are required. Stop with Ctrl+C or `make stop` from another terminal.

See the [local release guide](docs/release.md) for a [version manifest](release.json), architecture diagram, recovery guide and opt-in historical workflow. For the full development environment run `make setup`, then `make verify` with PostgreSQL 17 tools, OpenMP and Chrome installed. The [Docker demo](docs/release.md#docker-option) was verified on Apple Silicon with synthetic data.

## Reproduce the analysis and application

**Phase 1** includes a CSV profiler, a PostgreSQL raw loader and synthetic test data. **Phase 2** adds typed staging, a validated timeline and coverage profiles. See the [build commands, field dictionary and findings](docs/staging.md). **Phase 3** replays 455 mornings. In the held-out period, deadline-first identified 1,640 distinct late orders versus 405 for the milestone rule. Read the [operations memo](reports/decision.md), [rebuild guide](docs/simulation.md) and [synthetic queue](reports/examples/morning.csv).

**Phase 4** compares four model families in 20 Optuna trials tracked locally with MLflow. The selected XGBoost candidate flagged 1,591 distinct late orders. Deadline-first remains the recommended queue. See the [model card](reports/model-card.md) and [training guide](docs/modelling.md).

**Phase 4.5** begins with an [analysis of missed orders, repeated alerts and validation dates](reports/error-analysis.md). The [rolling validation report](reports/rolling-validation.md) compares geography, route history and transit features over 84 mornings. The [final eight-week benchmark](reports/advanced-model-card.md) found that deadline-first with one investigation per order caught all 662 confirmed late orders. See the [reproduction guide](docs/advanced-modelling.md).

**Phase 5** explains the frozen v1 risk score with TreeSHAP. See [two synthetic orders and queue-level factors](reports/explanations.md) and the [offline lookup guide](docs/explanations.md).

**Phase 6** exposes eight read-only operational routes through FastAPI. The [startup and API guide](docs/api.md) includes a synthetic demo, SQL replay checks, PostgreSQL setup and remaining verification limits.

**Phase 7** adds [cited morning briefings and order recommendations](docs/briefings.md). Run the offline demo to review a synthetic morning, an order and a provider fallback. Every action requires human review.

**Phase 8** adds [read-only investigations](docs/investigations.md) with eight tools, expiring follow-ups and optional local Langfuse traces. Replay three synthetic conversations with `PYTHONPATH=src .venv/bin/python scripts/check_investigations.py`.

**Phase 9** adds [fictional policy lookup and citations](docs/retrieval.md) to investigations. Compare keyword and offline vector search with `PYTHONPATH=src .venv/bin/python scripts/check_retrieval.py`.

**Phase 9.5** compares [keyword, hashed, dense and local graph retrieval](reports/policy-benchmark.md). On 24 policy questions the graph and dense rankings matched. Run the offline replay with `PYTHONPATH=src .venv/bin/python scripts/compare_policies.py`.

**Phase 10** compares four investigation configurations on 120 synthetic cases, including 90 frozen evaluation cases. Read the [results and limits](reports/evaluation.md) or [replay the benchmark](docs/evaluation.md).

**Phase 11** adds a five-page [Streamlit workspace](docs/application.md). Run `scripts/ui.sh` after installing the UI dependencies to explore a synthetic morning, investigate orders and compare results offline.

The [React and TypeScript workspace](docs/react.md) adds an order detail panel and a selector for local demo and historical services. Run `scripts/web.sh` after building the client.

The [MLflow model review](docs/mlflow.md) reproduces saved scores, compares candidates on the same validation window, and rehearses explicit promotion and rollback. The [Langfuse trace replay](docs/langfuse.md) links synthetic evaluation cases to redacted spans and compares local latency across the four AI configurations.

## Try the synthetic batch

From the repository root, use Python 3.9+ with the standard library.

```sh
python3 -m unittest discover -s tests -v
python3 scripts/prepare_data.py tests/fixtures/olist
```

Expect 4 orders, 5 items and 2 sellers. The profiler needs no database. For a database run, use Bash, a running local PostgreSQL server and matching client tools (psql 10+ for conditional commands). Use a plain database name with letters, digits and underscores. Set PGHOST, PGPORT and PGUSER if the local defaults do not apply. Use a local password file or interactive authentication. Use a role that can create the test database and its schemas.

```sh
pg_isready
createdb fulfilment_test
PGDATABASE=fulfilment_test tests/test_ingestion.sh
```

Use a fresh database ending in `_test` for each run. The integration test leaves a changed synthetic batch with three sellers for inspection. For a separate working database, run the following once, then repeat just the loader command as needed.

```sh
createdb fulfilment_demo
PGDATABASE=fulfilment_demo scripts/load_data.sh tests/fixtures/olist
psql -X -d fulfilment_demo -c 'TABLE raw.load_manifest'
```

Use a dedicated database. A changed input batch replaces the three raw tables' contents and current manifest together. See the [data guide](data/README.md) before loading real files.

## SQL pipeline

The analytical pipeline runs in numerical order. The API and retrieval schemas support the application.

| Directory | Responsibility |
| --- | --- |
| `sql/01_schema/` | Define source tables, types and keys. |
| `sql/02_staging/` | Standardise source fields and check joins between orders, items and sellers. |
| `sql/03_snapshots/` | Reconstruct one row per eligible order at each morning cutoff. |
| `sql/04_features/` | Calculate milestones and seller history using only information available by the cutoff. |
| `sql/05_ranking/` | Rank both queues with deterministic ties, a shared repeat-alert policy and suggested follow-up actions. |
| `sql/06_evaluation/` | Join subsequent outcomes to the queues and compare performance on later weeks. |
| `sql/07_modelling/` | Independently check model scores and ranking comparisons. |
| `sql/08_api/` | Provide restricted, read-only views over imported runs. |
| `sql/09_retrieval/` | Set up the optional PostgreSQL policy index. |

Start with one morning and verify the order counts before expanding the date range. Keep eventual outcomes out of ranking. Compare unique late orders flagged, the share of slots spent on eventual late orders and the time from first alert to deadline. Historical results can measure warning time. Estimating prevented delays would require a live pilot.

## Working with the repository

- Follow the [data guide](data/README.md) before loading source files.
- Put small synthetic cases in `tests/fixtures/` and SQL checks for duplicate orders, impossible timestamps and future information in `tests/sql/`.
- Write generated exports to `outputs/`. Keep reviewed, shareable examples in `reports/examples/`, charts in `reports/figures/` and the decision memo in `reports/`.
- Keep private plans, notes and experiments under `.local/`. Git ignores that directory.

## Licence and data

The [MIT licence](LICENSE) covers the original software and accompanying documentation. Olist distributes the [Brazilian e-commerce dataset](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The dataset is excluded from this repository. See the [data guide](data/README.md) for historical runs.
