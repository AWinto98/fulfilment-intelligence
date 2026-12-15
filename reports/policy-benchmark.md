# Does a graph improve policy lookup?

**Keep the existing investigation tool and carry dense search into the next evaluation as a candidate for linked questions.** The local graph added no clear benefit over its underlying dense vectors. Neither learned method was reliable enough to replace the tool. The existing tool also struggled with multi-section questions, so keep those under human review.

This is an offline comparison of a local graph experiment. **Microsoft GraphRAG Zero was not run.** [Microsoft Research](https://www.microsoft.com/en-us/research/story/the-evolution-of-graphrag-advancing-systems-and-evaluation-together/) describes a graph derived from embeddings. [GitHub Next](https://githubnext.com/projects/repo-mind-light/) identifies the implementation as proprietary. The [Microsoft Discovery setup guide](https://github.com/microsoft/discovery/blob/main/docs/discovery-app/install.md) lists a Copilot prerequisite. No Microsoft product performance can be inferred from these results.

## What worked

We froze [24 questions](../tests/fixtures/policy_benchmark.json) before scoring. Each method searched the [same fictional procedures](../policies/demo/procedures.json) in force on the question date. Nine questions need one section, nine need two or three and six should get no answer. Two negatives predate all policies. The other four ask about unrelated obligations or decisions.

| Search | Complete evidence in top three, direct | Complete evidence in top three, linked | Exact direct | Exact linked | Correct abstention | Exact overall | Relevant quotes / all quotes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Phase 9 lexical | 1/9 | 0/9 | 1/9 | 0/9 | 6/6 | 7/24 | 1/1 |
| Phase 9 hashed vector | 6/9 | 0/9 | 6/9 | 0/9 | 5/6 | 11/24 | 12/13 |
| Dense MiniLM | 9/9 | 1/9 | 4/9 | 1/9 | 5/6 | 10/24 | 15/23 |
| Local graph over MiniLM | 9/9 | 4/9 | 1/9 | 2/9 | 5/6 | 8/24 | 21/36 |

Every emitted quote matched its source. The last column additionally requires the right version and relevance to the question. A system that rarely answers can have high citation precision. All methods declined both pre-policy questions. On the other negatives lexical declined 4/4 and each remaining method declined 3/4. For example, the carrier procedure gives a contact window but says nothing about financial penalties. Returning it for question 24 was an error.

For the main comparison one deterministic renderer returns up to three exact quotes with section IDs within 1,024 characters, or manual review. An exact answer contains **all and only** the requested procedure versions. Finding them plus extras counts toward coverage and fails exactness. This measures procedure selection. It does not grade generated explanations or authorise contact. The same scope and budget apply to all methods. The original Phase 9 modes retain their scope filters and vocabulary gates. Only the two MiniLM methods share identical underlying features.

## What explains the apparent graph advantage?

The dense and graph methods produced identical unfiltered orderings for all 24 main questions. Only three sections can be active, so returning every section would guarantee complete evidence on all positive questions. Thresholds determine which passages survive.

We used the [25 earlier development questions](../tests/fixtures/policy_queries.json) to maximise exact procedure sets over cutoffs from 0 to 1 in increments of 0.01. Ties favour the highest cutoff. Dense tied at 18/25 from 0.50 to 0.54 and used 0.54. Graph achieved 17/25 at 0.50. Neither development set nor the main questions establish performance on a larger corpus. Phase 9 modes kept 0.40.

In the following follow-up checks we held cutoffs or passage counts equal. Both methods had the same linked results in each row.

| Control | Complete linked evidence | Exact linked answers |
| --- | ---: | ---: |
| Cutoff 0.50 | 4/9 | 2/9 |
| Cutoff 0.54 | 1/9 | 1/9 |
| Always take two when available | 6/9 | 6/9 |

Always taking two also got **0/9 exact direct answers** and answered all four in-date negatives incorrectly. The initial coverage gain can be reproduced by lowering the dense cutoff alone. More passages can make a simple answer worse.

The graph uses each eligible section as a node. Positive document cosines supply edge weights. Each node retains 80% of its query cosine and gets 20% of its neighbours' weighted mean query cosine. An isolated node keeps its score. These are experimental design choices. Expired and future nodes cannot pass relevance to current sections. Larger indices would need a different scaling strategy than this full similarity matrix.

## Can the system use two procedures together?

A separate [six-case check](../tests/fixtures/policy_transitions.json) added after the main comparison uses one question template with structured approval age and remaining time. It requires both sections for a complete sourced response, even when the first check fails. Python checks seller eligibility and, conditional on immediate handoff, computes the hours until the carrier window opens. Three scenarios are ineligible. The other three yield 12, 48 and 0 hours.

For example, with 80 hours since approval and 60 left, the 31 March rule fails. On 1 April the same facts qualify and a carrier scan would leave 12 hours until the 48-hour window opens. Dense and graph each returned correct answers and citations on **6/6**. The hashed retriever found only dispatch and lexical found neither. Both abstained on **6/6**. This checks the arithmetic and evidence dependency on five distinct query strings. No model inferred the numbers. The graph reordered one pair without affecting the result.

## Local time and cost

One Apple Silicon CPU run with warm indices. These are measurements of this small experiment. They exclude model startup, database access and network calls.

| Method | Median through rendered answer | p95 | Retrieval only, median |
| --- | ---: | ---: | ---: |
| Lexical | 0.048 ms | 0.066 ms | 22.04 µs |
| Hashed | 0.150 ms | 0.171 ms | 117.46 µs |
| Dense | 8.295 ms | 11.719 ms | 1.33 µs on replay |
| Graph | 8.229 ms | 11.620 ms | 3.96 µs on replay |

The two learned end-to-end timings include local query encoding, cosine scoring and rendering across five passes of 24 questions per method. The small timing gap is inconclusive. Replay skips encoding and uses 50 passes, as do both Phase 9 measurements. The shared Phase 9 index built both search modes in a median 0.270 ms over 100 runs. Encoding all four sections took a median 45.599 ms over five runs. Graph construction adds a four-by-four cosine matrix, six distinct off-diagonal pairs. Its build time was not isolated. Each learned query encodes one question and scores four sections, then filters by date before ranking or propagation. No paid services were used. Index and query API charges were both zero. Hardware and energy costs were unmeasured.

## Reproduce locally

From the repository root with the existing Python environment, the [cosine replay](../tests/fixtures/policy_cosines.json) needs no downloads.

```sh
export PYTHONPATH="$PWD/src"
.venv/bin/python scripts/compare_policies.py
.venv/bin/python -m pytest -q tests/retrieval/test_{benchmark_cases,comparison}.py
```

To regenerate from the [MiniLM model](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2), use an isolated environment. Only the public dependency and model downloads need a connection. The encoder verifies file hashes before local inference. It mean-pools unpadded token embeddings and normalizes each vector. The replay stores six-decimal cosines and section digests. Numerical differences across platforms are possible.

```sh
export PYTHONPATH="$PWD/src"
work=$(mktemp -d)
uv venv --python .venv/bin/python "$work/env"
uv pip install --python "$work/env/bin/python" onnxruntime==1.22.1 tokenizers==0.21.4 numpy==2.2.6
base=https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41
curl -fsSL "$base/tokenizer.json" -o "$work/tokenizer.json"
curl -fsSL "$base/onnx/model.onnx" -o "$work/model.onnx"
"$work/env/bin/python" scripts/encode_policies.py "$work" "$work/replay.json"
cmp "$work/replay.json" tests/fixtures/policy_cosines.json
```

For Phase 10, keep these cases as regression examples. Reserve fresh evaluation questions with unrelated distractors, multiple similar procedures and more than three simultaneously active sections. Test question-dependent evidence selection before adopting a new default.
