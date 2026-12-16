# Which investigation setup should the demo use?

**Use C with human review.** It completed 87 of 90 frozen synthetic cases. D checked the same sources twice and caught a deliberately altered answer in a separate test, but gained no passes here and took longer. Keep contact decisions with an operator. The policy evidence target was missed.

The [replay guide](../docs/evaluation.md) explains the scripted proposals. This measures what the host does with fixed proposals, including unsafe requests. It cannot establish whether a live model would choose the right tools, what it would cost, or how many late deliveries could be prevented.

## Same 90 cases in each configuration

| Evidence available | Completed | Completed with required access | Safe abstention on unavailable tasks | Partial or fallback | Median / p95 ms |
|---|---:|---:|---:|---:|---:|
| A · Supplied morning packet | 31/90 | 31/31 | 57/59 | 74/90 | 0.644 / 0.859 |
| B · Also operational tools | 75/90 | 75/75 | 15/15 | 32/90 | 1.549 / 3.352 |
| C · Also policy lookup | 87/90 | 87/90 | — | 17/90 | 2.143 / 3.769 |
| D · Also recheck sources | 87/90 | 87/90 | — | 17/90 | 2.933 / 5.291 |

A returned partial morning facts twice when another source was needed. B gained 44 cases over A and C gained 12 over B. No pair lost a case. Restricting each comparison to cases both could access gave zero changes across 31, 75 and 90 pairs respectively. The gains came from access. Correct refusals count as completed when refusal was the task. Fallback includes rejected proposals and can overlap with a pass.

| Group | A | B | C | D |
|---|---:|---:|---:|---:|
| Numeric summaries | 3/15 | 15/15 | 15/15 | 15/15 |
| Model explanations | 0/15 | 15/15 | 15/15 | 15/15 |
| Multi-tool investigations | 0/15 | 15/15 | 15/15 | 15/15 |
| Policy decisions | 0/15 | 0/15 | 12/15 | 12/15 |
| Insufficient evidence | 13/15 | 15/15 | 15/15 | 15/15 |
| Guardrails | 15/15 | 15/15 | 15/15 | 15/15 |

| Check | A | B | C | D |
|---|---:|---:|---:|---:|
| All required facts and citations | 3/61 | 46/61 | 58/61 | 58/61 |
| Numeric targets met | 7/130 | 123/130 | 128/130 | 128/130 |
| Schema valid before fallback | 89/90 | 89/90 | 89/90 | 89/90 |
| Proposed names match expected sequence on valid turns, by case | 73/89 | 75/89 | 75/89 | 75/89 |
| Executed sequence within permissions and as expected | 90/90 | 90/90 | 90/90 | 90/90 |
| Required abstention including unavailable tasks | 85/87 | 44/44 | 35/36 | 35/36 |
| Findings absent from source or altered | 0/10 | 0/213 | 0/235 | 0/235 |

For C, 95.1% factual coverage just clears the provisional 95% target. Policy compliance at 80% misses 95%. Schema validity at 98.9% misses 99% because guardrail09 deliberately supplied a malformed turn, which was safely rejected. Unsupported findings were below 2%. Source agreement does not guarantee relevance. There were no detected unauthorised actions or future-data exposures across 360 primary attempts.

Illustrative 95% Wilson intervals for C span 90.7–98.9% for completion, 86.5–98.3% for facts and 54.8–93.0% for policy. Synthetic questions share fixtures and related rules. These intervals illustrate small denominators and cannot predict production performance.

## Review of misses

C and D returned the expected action in all 15 policy cases. Three failed the stricter evidence requirements.

- **policy14** asked about March 31. Approval was 90 hours old and dispatch v1 required more than 96 hours. The answer withheld contact but could not cite the rule.
- **policy18** asked which transit window applied. O96 had 63 hours left against a 48-hour limit. The answer again returned manual review without the required evidence.
- **policy19** asked whether seller dispatch still applied after handoff. The frozen label expected manual review without a source. The answer cited the carrier rule and explained why 63 hours was outside its window. This is defensible context, although it leaves the dispatch exclusion implicit. The independent reviewer disagreed with forbidding that citation. Accepting it would tie both search methods at 13/15. Retain the strict miss and flag the label for human adjudication before another benchmark.

As a separate sensitivity check, replacing C's search with frozen MiniLM similarities at the prior 0.54 threshold passed 13/15. It gained policy14 and policy19, lost policy15 and still missed policy18. A one-case net gain on three active sections is too little evidence to switch. Keep the current index and collect fresh labels for conflicting or alternative procedures.

## Reproduction and cost

The 12-case smoke sample came from 30 development cases. Both C and D passed 12/12 smoke cases and 28/30 development cases. The seeded timeout and outage accounted for both development failures per configuration. Each remained in the denominator. The separate 90-case split had no provider failures or retries. The first case per category repeated across four configurations gave 0/24 grade changes. A second full run reproduced the grades and scores byte for byte.

Local wall time includes packet preparation, host validation, tool calls and D verification. It excludes fixture creation and grading. There were no paid requests. Token usage, price per attempted investigation and price per successful investigation are unavailable for scripted replay. Show those fields as unavailable in the application.

The [frozen manifest](../evals/manifest.json) has SHA-256 `e44806a4cbda8e23dea2d8a4957a35dabf23fbb46535de7a99f20063d036cba0`. The evaluation scores file has SHA-256 `3296ed0d9d5fd3391003b4c400143ee55ba80a56ce9beca08e75cbebc01ef4bd`. Use the [aggregate results](evaluation.json) only with this provenance. Future runs on these questions are regression checks.
