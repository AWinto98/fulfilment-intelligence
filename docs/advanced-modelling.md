# Comparing investigation policies and risk models

Start with the full [Phase 4 training run](modelling.md) and [rolling validation](../reports/rolling-validation.md). Keep the matching order, order-item, seller, geolocation and customer files under data/raw. The default paths are artifacts/ml/v1 and artifacts/ml/rolling-final. The rolling manifest records paths relative to the project root. Keep those files and that version of the code together.

## Offline reproduction

Run in the locked Python 3.12 environment with local OpenMP. Use fresh private output directories. Only load trusted local joblib files. The checksums detect changes and do not authenticate an untrusted source.

The historical locks pin the modelling source files. Use the matching checkout for an exact replay of an existing lock. Use the [model review walkthrough](mlflow.md) for the synthetic experiment and promotion rehearsal.

```sh
.venv/bin/python -m pytest -q
scripts/experiment.sh policies artifacts/ml/policy-example
scripts/experiment.sh validate artifacts/ml/advanced-example
scripts/experiment.sh lock artifacts/ml/advanced-example
scripts/experiment.sh evaluate artifacts/ml/advanced-example
.venv/bin/python scripts/check_benchmark.py artifacts/ml/advanced-example
```

The first command after the tests replays the earlier scores and checks daily results against rolling validation. The next trains challengers and writes scores.csv, validation.csv, sensitivity.csv, weekly tables and selection.json. Use --previous to select a different complete rolling directory for these two stages. Add --no-tracking to validate to disable local MLflow. Rows with identifiers and all fitted objects remain private.

Inspect selection before lock. The lock step checks selection against validation.csv, fits the finalists on eligible historical labels strictly before 2 July and saves locked.joblib, lock.json and its checksum. Evaluate checks inputs, code, model and dates before loading scores. It writes heldout.csv, heldout-weekly.csv, heldout-unseen.csv and evaluation.json, and refuses to overwrite heldout.csv. Any reproduction of this published test is a replay. Further tuning requires new evaluation data.

## Decisions and comparisons

Use 100 slots at 09:00 on each morning. Break score ties by earliest deadline then order ID. Daily re-entry is the original control. Skip-one and skip-two exclude the next one or two full calendar mornings following selection. Milestone re-entry requires a change among purchased, approved and carrier handoff since the last selection. Reserve guarantees 25 first alerts if available, filling the rest by rank. Once allows one investigation per order. Each strategy and policy has independent history, continuous across validation folds. History resets once at the start of the test window. Follow-ups after a first investigation are outside the once policy's budget.

The validation grid uses the 84 mornings and receipt boundaries described in [rolling validation](../reports/rolling-validation.md). Daily XGBoost ranking and LightGBM LambdaRank group binary relevance by morning. Both use the original ten predictors. The hybrid subtracts half a risk point per day remaining from base XGBoost. The ensemble averages within-morning percentile ranks for that classifier and the two rankers.

For each outer fit, use approximately the earliest 60% of training mornings for inner search training, the next 20% for selecting among eight seeded Optuna draws and the final 20% for calibration. Require receipts before the next block and remove overlapping orders from earlier blocks. The search uses resolved training snapshots only. Its distinct late counts serve as a tuning proxy. Refit the selected classifier on the first two blocks and fit a sigmoid to its log odds on the last block. Compare Brier scores only on labelled validation snapshots. The outer queues retain unknown outcomes.

Select the best deadline policy and the best learned strategy and policy independently. Require median warning at least as high as daily deadline-first where possible, then maximise distinct confirmed late orders, median warning and finally minimise repeat slots. Resolve ties alphabetically. Freeze both, retaining daily controls, the original milestone rule and base classifier for context. Use only the selected policies and daily for final metrics. No automatic promotion.

## Metric definitions

- Count each confirmed late order once per run and credit the week of its first alert. Warning is the time from first alert to the exclusive deadline. Weekly first catches sum to the period total.
- Precision@100 counts confirmed late slots divided by all budgeted slots. Recall@100 averages each morning's share of eligible confirmed late orders selected. NDCG@100 uses binary gains discounted by log base two of rank plus one, normalised against the best possible 100 from the full morning. Exclude mornings with no confirmed late candidate from recall and NDCG. Unknown outcomes contribute no confirmed gain and stay in the queue.
- Paired metrics compare the same late orders with daily deadline-first. Columns prefixed with same_policy compare with deadline-first under the same policy. Positive paired hours mean earlier model warning. A difference of cohort medians is a separate measure.
- The held-out sensitivity keeps only selections absent from every pre-July-2 candidate snapshot. It does not refill slots. Its paired comparison uses daily deadline-first on that subset.
- The final evaluation uses receipt evidence through 31 October 2018. Contradictory receipts, cancelled and unavailable orders, and missing outcomes remain unknown. Final status is excluded from scoring and historical fits.

The offline snapshot builder reproduces the [SQL simulation](simulation.md) from the original CSVs. Validation uses the saved PostgreSQL features. The date-bound label query runs in SQLite with timestamp strings. Timing in the lock and evaluation files covers estimator fitting and prediction with feature column selection on this machine, excluding feature engineering, storage and queue replay.
