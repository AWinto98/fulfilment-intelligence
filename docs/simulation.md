# Replaying morning decisions

Run after the [Phase 2 build](staging.md) on the same source fingerprint. Use PostgreSQL 17, Bash, Python 3.9+ and shasum. The SQL uses session-local temporary tables and never writes the original batch.

```sh
psql -X -d fulfilment_test -v ON_ERROR_STOP=1 -f tests/sql/03_cases.sql -f tests/sql/03_replay.sql -f tests/sql/03_swaps.sql
psql -X -d fulfilment_test -f tests/sql/03_example.sql
export PGDATABASE=fulfilment
scripts/simulate.sh 2017-04-03 2017-04-04
scripts/simulate.sh 2017-04-03 2017-04-10
scripts/simulate.sh
```

Dates are start-inclusive and stop-exclusive. Each invocation prints its private directory under artifacts/simulation. Run `python3 scripts/check_simulation.py PATH_TO_RUN` on that directory. The directory basename is the run ID, also saved in run_id.txt. A complete run has code.sha256, a batch and configuration manifest, the features and full ranks for every candidate, the selected queues, metrics, outcome counts, paired first alerts and later-due substitutions. Keep these local because they contain source identifiers. The [four-order example](../reports/examples/morning.csv) is synthetic.

## Information available at 09:00

Use recorded wall time. Purchase and milestone events at exactly 09:00 are visible. An observed delivery closes the order immediately. The promise expires at midnight after the promised day. Treat the recorded promise and seller assignment as known at purchase. Changes cannot be reconstructed. Keep orders with no items. Final cancellation and unavailability times are unknown, so status never filters the queue.

An observed customer receipt at or after purchase contributes to history from its timestamp, with one vote per order for the market and one per distinct linked seller. Receipt at the exclusive deadline is late. Tied receipts enter together. A candidate cannot already have a receipt. History uses receipt evidence even if a later handoff or final status will contradict it. Removing such records in advance would use future information.

Use the highest late share among linked sellers with at least 20 observed receipts. Break equal rates by larger sample then ID. If none qualify, retain the largest sample for context and use the market rate, or zero with no market history. Sparse history never adds points.

## Frozen strategies

The deadline strategy sorts by deadline then ID. The milestone strategy adds two points for approval at least 48 hours ago without a recorded handoff, one for age at least 72 hours, one for a supported seller above the market late share and one for at most 48 hours remaining. Rank by descending points then deadline and ID. These are the original development hypotheses. No thresholds changed after the pilot week.

Each queue takes up to 100 daily orders independently. Orders can return every eligible morning. Ambiguous timestamps, uncertain approval and multiple or missing sellers trigger manual review. Other actions follow the handoff state. A missing scan alone cannot establish whether a parcel actually moved.

## Measurement

- Development spans 3 April 2017 through 31 December 2017, validation 1 January through 1 April 2018 and evaluation 2 April through 1 July 2018. Count first alerts, distinct orders and repeats separately within each window.
- Treat 31 October 2018 at 23:59:59 as the observation boundary. Confirm lateness only from an observed receipt. Exclude contradictory receipts from both confirmed classes. Separate cancelled, unavailable, missing, delivered without a timestamp and censored slots. Every occupied slot stays in the denominator.
- Compare first-alert hours to deadline among confirmed late orders. Paired gains subtract deadline-strategy hours from milestone hours on the same order. Positive values mean earlier notice. Separate cohort medians alone cannot establish a timing gain.
- For each morning remove orders common to both queues, sort the remaining orders on each side by deadline and ID and pair by position. Report strictly later substitutions only. These are descriptive comparisons of slots, including repeat alerts.
- Use features.csv and ranks.csv for future comparisons. Keep outcomes isolated. Freeze modelling decisions before inspecting new held-out results and reserve fresh dates if tuning uses the reported evaluation.
