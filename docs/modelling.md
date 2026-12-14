# Training and reviewing morning risk models

Start with the full [Phase 3 simulation](simulation.md) and the matching PostgreSQL batch. Use Python 3.12, uv, PostgreSQL 17 client tools and an OpenMP runtime (Homebrew libomp on this Mac). Run from the project root. Use a fresh output name for each training run. Keep training files off shared drives.

```sh
uv sync --locked
export PGDATABASE=fulfilment
scripts/export_labels.sh
# Set RUN to the completed directory printed by scripts/simulate.sh
scripts/ml.sh smoke "$RUN" artifacts/ml/small-check
scripts/ml.sh train "$RUN" artifacts/ml/candidate
scripts/ml.sh score "$RUN" artifacts/ml/candidate
scripts/compare.sh artifacts/ml/candidate
.venv/bin/python -m pytest -q
scripts/mlflow.sh
```

Open [Morning risk](http://127.0.0.1:5050/#/experiments/1) on the machine running the server. Filter with `params.mode = 'train'` and compare unique_late and median_hours. The four smoke runs use a smaller sample. Only the held-out run contains the selected model binary. Stop the foreground server with Ctrl+C. The SQLite metadata lives under artifacts/ml and the local artifact store under mlruns. Start the server from the same project location. Avoid entering personal information in experiment names.

Tracking failures leave the JSON and CSV records available. Pass `--no-tracking` to a Python stage to skip MLflow. Keep prior model directories for rollback. Nothing automatically promotes a candidate. Only load joblib files from trusted local runs. The checksum checks consistency with the manifest, not trustworthiness of an external file.

## Artifact contract

- labels.csv contains only order IDs and receipt times. The exporter records the source fingerprint alongside it. Use the corresponding features.csv from a complete 455-day simulation.
- trials.json records parameters, weighting, trial timings, metrics and MLflow IDs. The per-trial CSVs contain calibration bins. selected.json and freeze.json identify the selected settings, ordered features, training boundaries, seed and hashes.
- candidate.joblib is the fitted scikit-learn pipeline. fixture.csv contains twelve fixed feature rows and expected scores for reload checks and Phase 5. Never send these rows to an external provider.
- scores.csv includes every evaluation candidate. comparison.csv, outcomes.csv and model_queue.csv come from PostgreSQL, which independently rebuilds the universe and checks deadlines and ranking. heldout.json and calibration.csv are the Python diagnostics. The score stage refuses to overwrite an existing evaluation.
- If the source, splits, feature schema or dependencies change, train into a fresh directory and rerun the checks. Do not tune against this evaluation window. A revised experiment needs an untouched evaluation period.

See the [model card](../reports/model-card.md) for model selection and release criteria.
