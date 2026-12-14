# Reproduce and serve v1 explanations

Use the local [Phase 4 environment](modelling.md), the original completed simulation and the matching v1 directory. Use a fresh output path. No labels, database connection or external service are needed.

```sh
# RUN is the simulation directory recorded in artifacts/ml/v1/freeze.json
OUT=artifacts/ml/explanations-example
scripts/explain.sh "$RUN" "$OUT"
PYTHONPATH=src .venv/bin/python scripts/check_explanations.py "$RUN" "$OUT"
.venv/bin/python -m pytest -q
```

Both commands accept --model for a compatible frozen v1 directory. Only load trusted local artifacts. Hashes detect changes but cannot authenticate a joblib file supplied by another party. Keep the SQLite store and manifest private. Only the two invented examples and aggregate statistics belong in the public report.

## What the build verifies

The input is the original binary XGBoost classifier and its identity-preserving finite-value preprocessing. The code checks training dates, dependency lock, source, feature and model digests, the ordered schema, and the twelve saved fixture predictions. It reproduces all 228,087 scores within absolute tolerance 0.000001 and checks every rank and the 9,100 queued keys against the saved exports. Predictions before and after explanation must be identical.

Native XGBoost TreeSHAP uses exact contributions with the fitted trees' path statistics. It needs no external reference rows. The bias plus ten signed column contributions must reconstruct the raw log-odds margin within 0.00001. A separate check applies the sigmoid and requires agreement with the uncalibrated score within 0.000001. Seven groups combine approval and its elapsed time, handoff and its elapsed time, and seller support and its rate difference. The remaining four inputs stand alone.

The completed run took a median of 8.38 ms per batch of 100 for attribution, grouping and checks on this machine. This excludes initial data loading, full-universe scoring and SQLite writes. The largest absolute margin discrepancy was 0.00000142. Independent reconstruction from stored factors gave a maximum score error of 0.000000304. The audit also checks all ten inputs of the first queued snapshot against the SQL feature export and exercises a rank-101 lookup.

## Read-only backend contract

Supply a trusted Version for the requested run. It contains run_id, source fingerprint, feature_hash, schema digest, model_sha256 and explanation format. The schema digest covers the ordered names and feature map. Each SQLite file is scoped to one version. Its primary key is the exact dataset wall-time cutoff plus the text order ID. The manifest records transformed columns, input units, group descriptions, timing, importance and output checksums.

```python
from pathlib import Path
from fulfilment.ml.explain import Lookup, Version

# Supply the expected version from the approved run configuration.
lookup = Lookup(Path("artifacts/ml/explanations-v1"), Path("artifacts/ml/v1"),
                Version(**expected_version))
record = lookup.get("2018-04-02T09:00:00", order_id, sql_reason)
```

Reuse the lookup across requests. Pass the SQL reason for the actual requested queue and snapshot. Each call reads one cached explanation or explains one other scored candidate from stored predictors without updating the cache. The batch helper accepts 1–100 unique snapshots. Raw order IDs and evidence references must stay local. No fallback triggers a model refit or re-ranking.

- An available record includes cutoff, order_id, deadline, version, score, margin, base_value, calibrated, unit and the typed factor summary from factors.py. Each factor includes feature, observed value mapping, direction, signed contribution, unit, description and evidence_ref. The reference joins the URL-encoded run, cutoff and order ID.
- Factors sort by descending absolute grouped contribution, breaking ties by group name. The increasing and decreasing fields point to the strongest group on each side or are null. Add their signed contributions and remainder to the bias for a compact reconstruction. Use either the compact form or the full factor list.
- Missing, unsupported or stale inputs cause the build to fail. The lookup returns unavailable with an empty factor list and deterministic SQL fallback text for unavailable artifacts, version mismatches or missing keys. It checks digests on opening and file metadata on each request. Reopen after a deliberate rebuild. Keep old caches separate from new model versions.

The SQL action remains authoritative for routing. Use the [synthetic examples and limitations](../reports/explanations.md) when presenting scores to operators.
