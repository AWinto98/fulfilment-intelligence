# Morning risk v1 · XGBoost candidate

**Retain deadline-first for operations.** The model identified 49 fewer confirmed late orders with the same median warning time. No model has been promoted. Use this candidate for offline explanation and error analysis only.

The [later model and policy comparison](advanced-model-card.md) used a separate eight-week test. This card describes the original frozen candidate.

## Held-out queue performance

Each method received 100 slots per day for 91 mornings from 2 April through 1 July 2018. All 228,087 eligible snapshots were scored. The shared PostgreSQL evaluator checked the complete order universe and ranks.

| Strategy | Distinct late orders | Late slots / 9,100 | Median notice | Known outcomes | Repeat slots |
|---|---:|---:|---:|---:|---:|
| Deadline-first | 1,640 | 4,362 (47.9%) | 39 h | 81.6% | 5,767 |
| XGBoost | 1,591 | 4,136 (45.5%) | 39 h | 73.8% | 6,156 |
| Milestones | 405 | 1,479 (16.3%) | 183 h | 85.3% | 6,582 |

The model spent 2,383 slots on outcomes that could not be confirmed, including 481 cancellations and 288 unavailable orders. Terminal status transition times are missing. Coverage differs between methods, so the 49-order gap does not establish a general statistical advantage. Actual prevention requires a live intervention study.

## Validation and selection

The objective was distinct late orders selected, then median hours from first alert to deadline, then earliest trial. Seed 1729. Four independent Optuna studies ran sequentially, varying regularisation or tree settings and whether to weight each order equally across its snapshots. Weighting varied alongside other parameters, so this comparison cannot isolate its effect.

| Family | Trials | Best validation count | Median notice |
|---|---:|---:|---:|
| Logistic regression | 2 | 818 | 63 h |
| Random forest | 4 | 1,263 | 39 h |
| XGBoost | 7 | 1,389 | 39 h |
| LightGBM | 7 | 1,383 | 39 h |

XGBoost trials 2 and 6 tied. Trial 2 used 40 trees, depth 4, learning rate 0.10137, minimum child weight 10.68934 and equal snapshot weights. The training fit was frozen without refitting on validation. The original SQL comparison used the same evaluation dates, so this is a held-out model comparison on a previously described period.

## Data and limitations

| Window | Initial snapshots | Removed for order overlap | Unknown labels after purge | Rows used | Late labels |
|---|---:|---:|---:|---:|---:|
| Development | 496,758 | 27,875 | 40,397 | 428,486 | 37,994 |
| Validation | 303,268 | 37,659 | 27,182 | 265,609 | 32,096 |
| Evaluation | 228,087 | 0 | 9,150 | 228,087 | 26,348 |

Only receipts available before 1 January 2018 informed training and only those before 2 April informed validation. Earlier partitions lose orders that appear in later ones. This leaves 36,839 training orders and reduces validation capacity used to 8,908 slots. Unknown labels stay in validation and evaluation queues. Compare strategies only on the complete evaluation window. The [simulation method](../docs/simulation.md) defines the deadline, re-entry policy and observation boundary.

Inputs are age, remaining hours, approval and handoff indicators and elapsed times, seller support, seller count, seller rate minus market rate and milestone ambiguity. Missing milestones use zero duration with separate flags. Seller assignment and promise are assumed known at purchase. No raw identifier, final status, receipt time or queue rank is a predictor.

**Interpret scores as ranking signals.** On 218,937 labelled evaluation snapshots, average precision was 0.485 and Brier score was 0.0829. In the 0.4–0.5 bin the mean score was 0.451 while 52.5% were late. Scores understated observed late shares in every bin. No calibration was fitted on evaluation data. Before communicating probabilities, reserve a separate historical calibration slice and verify on fresh data.

Source: [Olist Brazilian e-commerce data](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). See [local reproduction steps](../docs/modelling.md).
