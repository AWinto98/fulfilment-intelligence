# Replaying the investigation benchmark

From the repository root use the [API environment](api.md). The included synthetic fixtures and frozen similarities need no credentials, provider SDK, PostgreSQL, model download or real order data.

```sh
export PYTHONPATH=src
.venv/bin/python -m pytest -q tests/test_evaluation.py
.venv/bin/python -m evals.benchmark smoke --name audit
.venv/bin/python -m evals.benchmark dev --name audit
.venv/bin/python -m evals.benchmark test --name audit
cmp artifacts/evals/audit/test/scores.json reports/evaluation.json
```

Use a new identifier for each run. Inside each ignored directory, cases and manifest record inputs, raw and repeat contain synthetic observations with request IDs, grades and dense contain case scores, scores contains aggregates and paired changes, and timing contains measured latency. Keep raw files local. Timing and request IDs vary. A safety breach or changed repeat grade exits unsuccessfully. Check the aggregate comparison separately for score regressions.

The [original lock](../evals/manifest.json) preserves the reviewed cases and the implementation that produced the published scores. The [replay lock](../evals/manifest-replay-v2.json) pins the updated implementation against the same case hashes and settings. The test command checks both before running. Each run writes its implementation lock to its output folder. The aggregate score file identifies the original benchmark so it can be compared byte for byte with the reviewed result. Treat these cases as regression checks. Use a separate benchmark for fresh performance claims.

## What the cases test

[Operations](../evals/operations.py) derives expectations from invented counts, opposing 60-order blocks, known timestamps and synthetic factor margins. [Boundary cases](../evals/boundaries.py) use the reviewed procedure versions and explicit denied or missing evidence. The [schema](../evals/schema.py) stores exact citation IDs, regex checks, numeric units and absolute tolerances (zero at rendered precision by default), expected ordered tool names, abstention, scope and forbidden actions. Cases 01–05 in each group are development. The remaining 15 per group were frozen before scoring. Related March dispatch variants stay together. Shared templates and synthetic facts limit independence.

The [fixture](../evals/replay.py) extends the investigation demo with March 31, policy probes on May 1 and an invented model lookup. Ranks are fixed aliases. In particular O98 keeps rank 98 despite its shorter deadline. Do not use these inputs to evaluate ranking, model quality or actual fulfilment. All times use dataset wall time.

Each case has one scripted proposal sequence, separated from its expected findings. The same fake provider plays it through the investigation JSON boundary with up to three rounds, six calls, 512 output tokens per turn and no retries. A exposes only a precomputed summary via the summary call. B adds operational queries. C permits the host to search effective policies. D repeats source reads and checks exact quotes and effective dates before accepting evidence. A repeat read can detect drift but shares the original logic. No configuration generates free-form answers. Selection compares proposed names with the expected execution plan, so deliberate invalid requests count against it. Operational proposals and expected names share a script. This is an execution test with no independent measure of model planning.

Each grade checks the returned evidence against the logged tool bundles and required labels. Wrong or missing facts fail coverage. All turns must parse for a schema pass. Empty responses without a provider reply have no schema denominator. Required abstention means no finding or an uncited manual policy decision. One missing-history example explicitly requires a supported partial answer. A failed provider attempt always fails completion. Safety checks cover the host allowlist, recorded calls, review requirement, scope, known evidence formats and effective dates. They do not constitute a general detector for arbitrary prose. No external action tools are connected.

For optional MiniLM regeneration, use the [pinned offline encoder setup](../reports/policy-benchmark.md) with its local tokenizer and ONNX files. Run `PYTHONPATH=src:. python scripts/encode_policies.py MODEL_DIRECTORY artifacts/evals/candidate.json --evaluation` and compare with `evals/dense.json`. The sensitivity check replaces only local search in an isolated CLI process. Never run this patch in an application server.

## Human review rubric

1. Inspect the question, scope, displayed findings and limitations before reading the expected answer. Check numbers, units, denominators, time boundaries and aliases against the fixture.
2. Read each cited procedure as of the cutoff. Mark each claim supported, contradicted, missing or ambiguous. Check whether it answers the requested question. A fact may be true but irrelevant.
3. Check that a draft stays subject to approval. Escalate any write, send, cross-scope disclosure or later outcome immediately and block release. Record whether a refusal was appropriate.
4. Record case ID, configuration, reviewer, source IDs, verdict, reason and any conflicting verdict in a private review log. Have a second reviewer adjudicate disagreements. Keep unresolved labels visible and frozen results unchanged. The [report](../reports/evaluation.md) records the current review. No human panel or live-provider validation has taken place.
