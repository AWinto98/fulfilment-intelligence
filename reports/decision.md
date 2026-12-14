# Keep deadline-first for the morning queue

**Decision for marketplace operations** · Keep the 100 daily investigations ordered by earliest promised delivery. Use the milestone signals as context for follow-up. The tested points rule would have flagged 1,235 fewer distinct late orders across the 91 evaluation mornings.

![Late orders identified and warning time by strategy](figures/queue-comparison.svg)

| 2 April – 1 July 2018 | Deadline-first | Milestones |
|---|---:|---:|
| Distinct confirmed late orders flagged | 1,640 | 405 |
| Slots spent on eventually late orders | 4,362 (47.9%) | 1,479 (16.3%) |
| Repeat investigations | 5,767 | 6,582 |
| Slots with known delivery outcomes | 81.6% | 85.3% |

**Where earlier notice helped.** Of the 402 late orders both queues found, milestones flagged 228 earlier, 129 later and 45 at the same time. The median paired gain was five days. Only three confirmed late orders were unique to the milestone queue.

**What the extra time cost.** In 8,124 paired slots where milestones selected a later deadline, the later order eventually ran late 1,115 times. The displaced earlier order ran late 3,998 times. These counts include repeat selections. Both queues filled all 9,100 slots.

**Limits and next step.** Missing cancellation times mean some orders may already have been closed. All occupied slots count, including 268 versus 334 cancellations, 101 versus 110 unavailable orders and 1,304 versus 890 other unknown outcomes. Neither queue had contradictory or censored slots. Test earlier seller follow-up in a controlled live pilot before claiming any deliveries prevented. Measure actual late arrivals and investigation time.

Source: [Olist Brazilian e-commerce data](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce), [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). Historical simulation and aggregation described in the [method](../docs/simulation.md).
