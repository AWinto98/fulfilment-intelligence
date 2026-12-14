# Where the morning queues disagreed

**Keep deadline-first as the default.** It found 1,640 of the 1,674 distinct confirmed late orders eligible at least once from 2 April through 1 July 2018. That leaves room for at most 34 additional confirmed catches on these dates. Compare warning time alongside coverage when evaluating a replacement.

The [frozen v1 comparison](model-card.md) used 100 slots on each of 91 mornings. This retrospective analysis covers all 228,087 snapshots of 23,350 orders. First alerts reset at the start of the period.

| Confirmed late orders | Distinct orders |
|---|---:|
| Both queues | 1,586 |
| Deadline-first only | 54 |
| XGBoost only | 5 |
| Neither | 29 |

All 54 deadline-only cases already had a carrier handoff at their first alert. One had multiple sellers. Four of the five model-only cases had a handoff and one had approval only. Test whether time in transit relative to similar shipments helps distinguish risk after handoff. These counts alone cannot establish which feature caused a miss.

For the 1,586 shared orders, deadline-first alerted earlier on 484, XGBoost on 295 and both on the same morning on 807. The median paired difference was zero hours. Each strategy's median warning across its own confirmed late orders was 39 hours.

## Where repeat slots went

| Outcome | Deadline first alerts | Model first alerts | Deadline repeats | Model repeats |
|---|---:|---:|---:|---:|
| Confirmed late | 1,640 | 1,591 | 2,722 | 2,545 |
| Confirmed on time | 1,236 | 899 | 1,829 | 1,682 |
| Unknown | 457 | 454 | 1,216 | 1,929 |

The model first flagged three fewer orders with unknown outcomes yet spent **713 more repeat slots** on them. The difference comprises 321 more missing-outcome repeats, 210 more cancellations, 186 more unavailable and four fewer delivered without timestamps. Final statuses lack event times and cannot filter the morning queue. A cooldown experiment must apply to both strategies using information available that morning. The number of additional late orders a cooldown could surface remains unmeasured.

## Evaluation design for subsequent experiments

Use three consecutive 28-day validation windows beginning 1 January, 29 January and 26 February 2018. Expand training history at each start. Fit only on receipts observable strictly before that start. Reconstruct label validity at each boundary without undated terminal statuses. Keep every eligible validation candidate. Pool the 84 mornings chronologically so repeated orders and policy state carry across folds.

Use receipts before 2 July to assess these January–March decisions. With an April 2 cutoff, 34,563 of 106,022 final-fold snapshots (32.6%) have deadlines too late to confirm lateness. With July 2, five do. Retain April 2 as a sensitivity check and report unknowns separately. Keep April–July v1 decisions exploratory. Compare distinct confirmed late orders at 100 slots per morning, median first warning and paired timing against deadline-first. Flag any loss of median warning before considering a replacement.

Reserve **2 July through 26 August 2018** for a single comparison after freezing features, training, policy and model choices. Coverage checks found 110,777 eligible snapshots of 14,336 orders over 56 mornings. Even the quietest morning had 948 candidates. Of these orders, 14,287 have at least 30 days from deadline to observation end. This buffer describes follow-up time only. Retain all orders and report outcome coverage through 31 October. Some orders can carry over from earlier dates. Separately report selections absent from all earlier pre-July-2 candidate snapshots within the same queues, without filling their remaining slots again.

## Reproduce offline

Use the matching [simulation and model exports](../docs/modelling.md). Set RUN to the completed full simulation directory and adjust the model path if needed. Compare the orders file hash with the original profile. The audit checks frozen feature and label hashes, reconstructs rankings and reconciles queue membership and totals with the saved SQL exports.

```sh
PYTHONPATH=src .venv/bin/python -m fulfilment.ml.audit "$RUN" artifacts/ml/v1
.venv/bin/python scripts/check_holdout.py data/raw/olist_orders_dataset.csv --stop 2018-08-27
.venv/bin/python -m pytest -q
```
