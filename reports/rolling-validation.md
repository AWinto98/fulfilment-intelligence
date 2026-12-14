# Do distance and transit history improve the morning queue?

**Retain deadline-first.** It surfaced 135 more distinct confirmed late orders than the strongest XGBoost configuration over 84 validation mornings. All six queues gave 39 hours of median first warning. Adding geography reduced unknown-outcome slots by 371 compared with the base model, but caught five fewer distinct late orders.

## Results for 1 January through 25 March 2018

Each strategy filled 8,400 slots. Earlier and later count first alerts on confirmed late orders shared with deadline-first. The paired median difference was zero hours in every comparison.

| Strategy | Distinct late | Late slots | Unknown slots | Repeat slots | Shared | Earlier | Later |
|---|---:|---:|---:|---:|---:|---:|---:|
| Deadline-first | 1,776 | 4,876 | 1,869 | 5,408 | 1,776 | — | — |
| Base XGBoost | 1,641 | 4,245 | 3,187 | 5,790 | 1,539 | 204 | 577 |
| + Geography | 1,636 | 4,489 | 2,816 | 5,756 | 1,527 | 255 | 531 |
| + Route history | 1,496 | 4,112 | 3,292 | 5,983 | 1,395 | 251 | 530 |
| + Relative transit | 1,630 | 4,323 | 3,041 | 5,794 | 1,530 | 210 | 572 |
| + All groups | 1,563 | 4,393 | 2,948 | 5,898 | 1,464 | 267 | 535 |

Each addition starts from the same ten base predictors. The base already includes time since handoff. The results are exploratory because Phase 4 selected the XGBoost settings on overlapping weeks. Adding columns can change which predictors XGBoost samples for each tree. Small differences do not establish a reliable feature effect.

## What the model could know

- Geography uses seller and customer state, interstate status and great-circle distance between ZIP-prefix median coordinates. Assume locations and this undated lookup were available at purchase. No route is assigned to multi-seller orders. Missing values have explicit flags. Of 279,335 candidate snapshots, 274,469 had a known state pair and 273,003 had a distance estimate.
- History uses receipts visible by 09:00, including ties. Each order contributes once. Late rates require a deadline. Mean transit time requires a handoff between purchase and receipt. Use each state pair after five qualifying observations for that statistic, otherwise the market estimate. Flags identify fallback and missing history. Route-specific transit estimates covered 271,472 snapshots.
- Relative transit compares elapsed time after handoff with the historical mean and subtracts estimated remaining transit from hours to deadline. Remaining transit has a floor of zero. Both features are zero before handoff or without duration history.

## Timing and checks

Refit the frozen v1 XGBoost settings with seed 1729 on 1 January, 29 January and 26 February. The expanding fits used 36,839, 42,457 and 48,363 distinct orders respectively. Only receipts strictly before the fit boundary supplied labels. Exclude contradictory handoffs visible then. Undated final statuses never enter. Score all eligible orders over the following 28 days per fit. Rank daily by descending score, deadline and ID. Count distinct orders and repeats across the full 84 days.

Use receipts before 2 July to judge these decisions. Under the shorter 2 April observation limit, deadline-first caught 1,422 distinct late orders versus 1,316 for both base and geography, 1,218 for route history, 1,309 for relative transit and 1,246 for all groups. Median warning fell 24 hours short of deadline-first for every model under that limit (39 versus 63 hours). Unknown outcomes remain in the queues. See the [observation window analysis](error-analysis.md). The reserved July–August mornings remain unscored.

## Reproduce offline

Use the [Phase 4 environment and frozen exports](../docs/modelling.md), the original profile at data/processed/profile.json and the matching raw orders, items, sellers, customers and geolocation CSVs. Set RUN to the full Phase 3 simulation directory. Choose a fresh output path.

```sh
scripts/rolling.sh "$RUN" artifacts/ml/rolling-example
.venv/bin/python -m pytest -q
```

The command checks hashes for the original three tables and snapshot export, records additional file hashes and verifies all 8,400 deadline-first ranks against the PostgreSQL queue export. It runs rolling_labels.sql in memory using SQLite and ISO wall times. No live PostgreSQL connection is required. Validation scores contain private identifiers. Keep validation.csv, results.json and manifest.json local. Use --no-tracking to skip local MLflow.

The next experiment should compare re-entry policies at the same capacity for each strategy. Keep daily re-entry as the control and check whether reducing repeats costs warning time.
