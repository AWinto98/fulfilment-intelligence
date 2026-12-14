# What moved the morning risk score?

**Time to the promised deadline was the strongest factor on average** in the frozen XGBoost queue. Order age ranked second and carrier handoff third. These explanations describe the original model's scores. The operational recommendation remains [deadline-first](advanced-model-card.md).

![Signed log-odds contributions for two invented orders](figures/score-factors.svg)

## Two synthetic snapshots at 09:00

**Awaiting handoff · score 0.7180.** The order is 96 hours old and has 15 hours left. Approval was recorded 90 hours ago. No carrier handoff is visible. Time remaining raises the raw score by 2.927 log-odds, while age lowers it by 0.391. Other factors together add 0.756, including 0.657 from the handoff group. The seller has no observed delivery history, so the rate uses the market fallback. Check the handoff record before contacting the seller.

**In transit · score 0.0263.** The order is 72 hours old with 255 hours left. A carrier handoff was recorded 48 hours ago. Age lowers the raw score by 0.619 log-odds. The selected seller has 120 observed deliveries and a late share four percentage points below the market. The seller-history group lowers the raw score by 0.530. Time remaining adds a small 0.081 in this particular combination of inputs.

Both examples start at −2.3574 log-odds. For the first order, adding +2.9269, −0.3905 and the +0.7557 remainder gives a raw margin of about 0.9347. Applying the sigmoid gives 0.7180. The output is an uncalibrated ranking score. A log-odds contribution cannot be read as a percentage-point change in delivery risk.

The [complete synthetic records](examples/explanations.json) include all observed values, signed contributions, evidence references and both strongest directions.

## Average absolute contribution on the queue

| Factor | Mean absolute log-odds |
|---|---:|
| Hours to deadline | 1.8890 |
| Order age | 0.7220 |
| Carrier handoff | 0.4334 |
| Seller history | 0.1156 |
| Approval | 0.0472 |
| Seller count | 0.0030 |
| Milestone ambiguity | 0.0000 |

The calculation sums signed contributions within each group before taking the absolute value. Each of the 9,100 selected snapshots gets one vote. These represent 2,944 distinct orders from 2 April through 1 July 2018, so repeat alerts have extra weight. These averages apply to the selected queue.

TreeSHAP allocates credit across related signals such as order age and elapsed time since handoff. The sign compares the fitted score with the model reference. It cannot establish the effect of changing an input. Sparse seller history uses the market rate below 20 deliveries. A missing scan does not prove a missed handoff. The ambiguity flag still matters for manual routing even though its attribution was zero here.

[Reproduction, integrity checks and lookup contract](../docs/explanations.md)
