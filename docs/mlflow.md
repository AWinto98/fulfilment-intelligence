# Track and review Phase 04 models locally

The Phase 04 trainer can record trial metadata in local MLflow SQLite. The local
JSON and CSV files support the same training and model checks with tracking
disabled. The workstation review registry selects a model for local review.
The simulator's strategy and the served release keep their existing model
selection.

## Train and reproduce a synthetic run

Use the [modelling environment](modelling.md) from the project root. Pick a fresh
workspace directory for the commands.

```sh
WORK=.local/model-review
scripts/model-review.sh fixture "$WORK/exports"
scripts/ml.sh train "$WORK/exports" "$WORK/baseline" --synthetic --no-tracking
scripts/ml.sh train "$WORK/exports" "$WORK/candidate" --synthetic \
  --seed 28 --tracking-db "$WORK/tracking.db"
scripts/model-review.sh verify "$WORK/exports" "$WORK/candidate" --synthetic
```

The fixture contains no historical orders. Synthetic mode checks both export
hashes against the generator and runs four trials across the logistic and
forest families. Historical mode uses the full Phase 04 training budget and
the matching Phase 03 export and local labels. Use those inputs in place of
`"$WORK/exports"` and omit `--synthetic` on the training and review commands.
The legacy `score` operation remains the separate, frozen held-out evaluation.

The `verify` command checks the stored model and fixture checksums, matches the
fixture features to the validation export, and rebuilds the selected pipeline
from the recorded parameters and seed. It compares the twelve validation
fixture scores from the fresh fit and saved model with an absolute tolerance of
`1e-6`. Keep the originating source exports and dependency lock to repeat this
check. Only provide joblib files you trust. The checksums verify consistency
within a trusted local bundle.

## Find the run in MLflow

Start a foreground viewer on loopback and open the **Morning risk** experiment.
Use `scripts/mlflow.sh` without an argument for the standard training database.

```sh
scripts/mlflow.sh "$WORK/tracking.db"
```

Open [MLflow on port 5050](http://127.0.0.1:5050). Filter the experiment with
`params.run_id = '<run_id from freeze.json>'` to see every trial across model
families. The selected trial's MLflow ID appears under `selected.run_id`.
Review the queue metrics and open `aggregate.json` for the provenance, feature
order, selected parameters and calibration bins for that trial. Stop the
foreground viewer with Ctrl+C.

The older file workflow starts with the model output directory and its
`trials.json`, `freeze.json` and per-trial calibration CSVs. MLflow lets a
reviewer filter a single experiment by source hash, run ID, seed or period and
compare trials across output directories. Replay still takes one `verify`
invocation and the local data and bundle in either workflow. In a synthetic
check, four trial records shared one training ID and the selected record
linked back to the exact fixture replay. Disabling tracking removes the
MLflow lookup step without changing verification.

The tracker records identifiers for runs, input hashes, the split boundaries
and observed validation span, feature names, model parameters, queue metrics
and aggregate calibration counts. The tracking adapter writes those records
to a local SQLite store and colocated local file artifacts. Training rows,
scores per row, model binaries and model cards stay in their owner-accessible
training and review directories. If the tracker is unavailable, training warns,
continues and leaves the MLflow ID empty for affected trials. Pass
`--no-tracking` to run without importing MLflow. Existing tracking data and
earlier local artifacts can be retained when the viewer is stopped.

## Compare, approve and roll back

Prepare the initial review using a trusted local Phase 04 model. This can be the
synthetic baseline trained above or an existing historical `artifacts/ml/v1`
bundle with its original simulation and matching labels and lock. Omit
`--registry` to prepare the first selection. A first-selection report records
`current: null` explicitly.

```sh
scripts/model-review.sh compare "$WORK/exports" "$WORK/baseline" \
  "$WORK/baseline-comparison.json" --synthetic
```

Review the comparison and create a local approval card. The comparison shows
validation dates, queued slots, known and late slots, distinct late orders,
median first-alert hours, average precision, Brier score and calibration bins.
The card is a JSON object with these fields.

| Field | Value |
| --- | --- |
| `model_id` | Candidate model ID from the comparison |
| `current_model_id` | Current comparison model ID, or JSON `null` for the first selection |
| `comparison_sha256` | SHA-256 of the exact comparison JSON file |
| `feature_schema` | The ordered `feature_schema` array from the comparison |
| `decision` | `"approve"` after review |
| `reviewer` | Reviewer name or local handle |
| `rationale` | What the validation results support |
| `limitations` | Known constraints and appropriate uses |

Get the comparison hash with `shasum -a 256 "$WORK/baseline-comparison.json"`.
An approval is explicit and tied to the model, its feature schema and the
current model shown in the comparison. Use synthetic approvals only for
exercising the workflow. The [historical model card](../reports/model-card.md)
documents the evidence for retaining deadline-first in operations.

```sh
scripts/model-review.sh promote "$WORK/exports" "$WORK/registry" "$WORK/baseline" \
  "$WORK/baseline-comparison.json" "$WORK/baseline-card.json" --synthetic

scripts/model-review.sh compare "$WORK/exports" "$WORK/candidate" \
  "$WORK/candidate-comparison.json" --registry "$WORK/registry" --synthetic
```

Write `"$WORK/candidate-card.json"` after reviewing this comparison. Record the
candidate model ID in `CANDIDATE_ID` for the rollback command. Both models
score the same order-disjoint validation rows, with daily re-entry and 100
slots per morning. Unknown outcomes can occupy slots. The comparison requires
matching source and export hashes, dependency lock, split dates and ordered
schema. A separate registry can review another source or schema.

```sh
scripts/model-review.sh promote "$WORK/exports" "$WORK/registry" "$WORK/candidate" \
  "$WORK/candidate-comparison.json" "$WORK/candidate-card.json" --synthetic
scripts/model-review.sh rollback "$WORK/exports" "$WORK/registry" \
  --expect-current "$CANDIDATE_ID" --synthetic
```

Promotion recomputes both sides and checks fixture reproduction before
updating `selection.json` atomically. The archive retains each selected
model, its fixture and freeze metadata, and the approval and comparison under
`registry/models/<model-id>`. Rollback checks the target bundle and switches
the pointer to the previous selection. These commands work with tracking
disabled or unavailable.
