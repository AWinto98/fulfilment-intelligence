# Morning triage after the eight-week test

**Keep deadline-first. Pilot one initial investigation per order, with follow-up work recorded separately.** At 100 slots each morning this caught all 662 confirmed late orders observed in the test, 12 more than daily re-entry. For the 650 orders both policies caught, the median gain was 72 hours. The team would open 5,600 distinct cases instead of 2,067, so follow-up workload matters.

## Locked test · 2 July through 26 August 2018

The 56 mornings contained 110,777 eligible snapshots of 14,336 orders. Of those orders, 343 had unknown outcomes through 31 October. Each queue filled all 5,600 slots. Counts reflect historical detections. Only a live pilot could measure prevented delays.

| Strategy | Re-entry | Distinct late | Median warning | Repeat slots | Unknown slots |
|---|---|---:|---:|---:|---:|
| Deadline-first | Daily | 650 | 39 h | 3,533 | 1,172 |
| Deadline-first | Once | **662** | 111 h | 0 | 311 |
| Combined XGBoost | Daily | 357 | 87 h | 4,371 | 1,452 |
| Combined XGBoost | Once | 613 | 135 h | 0 | 318 |
| Base XGBoost | Daily | 565 | 63 h | 4,164 | 1,766 |
| Base XGBoost | Once | **662** | 135 h | 0 | 324 |
| Milestone rule | Daily | 317 | 87 h | 4,011 | 864 |
| Milestone rule | Once | 607 | 111 h | 0 | 286 |

**Why the combined model lost.** Its 135-hour median covers a different set of orders. On the 613 confirmed late orders also caught by deadline-first under the once policy, the model alerted earlier on 255, later on 310 and at the same time on 48. Its paired median was 24 hours later. The base model was a reference included before evaluation. It tied deadline-first on coverage and gave a zero-hour median paired gain. Choosing it now would require fresh validation.

**Previously unseen orders.** Of 14,336 eligible orders, 12,599 had never appeared in the earlier simulation. Keeping the original selections without backfilling, deadline-first caught 601 confirmed late orders with one alert and 589 with daily re-entry. Combined XGBoost caught 552 with one alert. The full 49-order deficit remained.

**Weekly variation.** The combined model led deadline-first in four of eight weeks on first catches under the once policy. In week five it caught 74 versus 115. First catches can shift across weeks when a rule alerts earlier. Weekly counts are dependent and the total advantage in this test should not be assumed for other periods.

**Workload trade-off.** Daily deadline-first had 2,028 confirmed late slots, including repeats, versus 662 with one investigation. That changes slot precision from 36.2% to 11.8%. More distinct cases could cost more time than reviewing known ones. The replay assumes equal effort per slot and resets alert history at the start of the window. A pilot should track handling minutes, re-openings, false alarms and overdue follow-ups before making the change permanent.

## How we selected the finalists

The rolling comparison used 279,335 candidates over 84 mornings from January through March. The 13 strategies and six policies produced 78 combinations. We maximised distinct confirmed late orders subject to a 39-hour warning floor. The once policy won for both finalists. The model led by 208 on validation. With outcomes observed only until 2 April its lead shrank to four, a warning that label maturity affects the result.

| Validation strategy | Late with daily re-entry | Late with one investigation | Median warning with one investigation |
|---|---:|---:|---:|
| Deadline-first | 1,776 | 2,095 | 159 h |
| Milestone rule | 533 | 1,830 | 375 h |
| Base XGBoost | 1,641 | 2,187 | 207 h |
| Geography | 1,636 | 2,232 | 231 h |
| Route history | 1,496 | 2,265 | 231 h |
| Relative transit | 1,630 | 2,208 | 207 h |
| Combined XGBoost | 1,563 | **2,303** | 279 h |
| XGBoost ranker | 1,544 | 2,176 | 183 h |
| LightGBM LambdaRank | 1,620 | 2,177 | 207 h |
| Tuned XGBoost | 1,594 | 2,167 | 183 h |
| Tuned with sigmoid calibration | 1,594 | 2,167 | 183 h |
| Deadline and risk hybrid | 1,768 | 2,114 | 183 h |
| Rank ensemble | 1,621 | 2,180 | 207 h |

For deadline-first, skipping one morning caught 1,904, skipping two caught 1,931, requiring a new milestone caught 2,082, and reserving 25 first alerts caught 1,809. For the two daily rankers, Precision@100, mean Recall@100 and NDCG@100 are available alongside all policies in the [validation grid](benchmark/validation.csv). Rank metrics give credit for repeated selection of the same late order. The business objective credits its first alert only.

## Candidate and limitations

The frozen challenger used the [ten base features](model-card.md) plus [geography, route history and relative transit](rolling-validation.md). XGBoost used 40 depth-four trees with seed 1729. Refit used 957,768 snapshots of 77,910 orders with labels known before 2 July. No fitted order entered the test. The base and combined fits took approximately 0.61 and 1.01 seconds respectively on the local machine. Batch scoring took about 10 and 13 milliseconds respectively, excluding feature preparation and replay.

The validation Brier score changed from 0.1522 to 0.1513 after sigmoid calibration of the tuned classifier. The base classifier scored 0.1462. Use scores for ranking only. The undated location lookup, unknown status transition times and incomplete outcomes limit interpretation. The evaluation period has now been used. No candidate was promoted.

[Reproduction and metric definitions](../docs/advanced-modelling.md) · [Earlier label cutoff](benchmark/sensitivity.csv) · [Validation by week](benchmark/validation-weekly.csv) · [Final metrics](benchmark/heldout.csv) · [Final weeks](benchmark/heldout-weekly.csv) · [Unseen orders](benchmark/heldout-unseen.csv)
