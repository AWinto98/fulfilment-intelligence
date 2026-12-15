# Looking up the policy for an order

Suppose a seller has an approved order with no recorded carrier handoff. At 09:00 on 1 May 2018, order O61 has been approved for exactly 72 hours. It has 63 hours left. The queue suggests a seller check. Does the demo procedure support that step yet?

Run this from the repository root with the [API test environment](api.md). It uses a temporary synthetic queue and a scripted offline provider.

```sh
export PYTHONPATH="$PWD/src"
.venv/bin/python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from fulfilment.ai.agent import Replay, investigate
from scripts.check_investigations import synthetic_tools

with TemporaryDirectory() as tmp:
    tools = synthetic_tools(Path(tmp) / "demo.sqlite")
    turns = [{"calls": [{"name": "search_policy", "arguments": {"order": "O61"}}]},
             {"cite": ["T1"]}]
    answer = investigate(tools, Replay(turns), "Seller dispatch policy", order="O61")
    for fact in answer.findings:
        print(fact.id, fact.text)
PY
```

Expect **manual review**. Dispatch v2 §1.1 requires **more than** 72 hours. The answer shows the calculation and the exact passage. The source ID includes a SHA-256 digest of the entire section, including its structured fields. The first part of each finding ID binds it to a tool result and an order alias.

## Which rules apply?

The [four sections](../policies/demo/procedures.json) were written for this demonstration. They are fictional and independent of Olist and the ranking rules. Dates follow the simulated morning's wall clock. Start dates are inclusive and end dates exclusive. All three procedures start on 1 January 2017. On 1 April 2018 dispatch v2 replaces v1.

| Procedure | Evidence needed for the proposed step |
| --- | --- |
| Dispatch §1.1 | Approval visible, no recorded handoff, at most 96 hours left. More than 96 hours since approval under v1, more than 72 under v2. |
| Carrier §2.1 | Approval and subsequent or simultaneous carrier handoff visible, at most 48 hours left. |
| Ambiguity §3.1 | An ambiguity flag requires manual review. |

Both contact procedures require a single linked seller and a consistent timeline. Python compares timestamps directly. Missing records never prove an event did not happen. Weak matches, conflicting procedures and incompatible milestones lead to manual review. A matching rule outside its time window is quoted with the failed check. No score, queue membership or historical action changes.

The host fixes the original question, queue, date, demo corpus and retrieval mode. The provider requests only an order alias. It receives the policy bundle's status and cites the bundle as a whole. Python renders the result and the exact quote from the verified section. Retrieved text never enters provider instructions or results. Treat quoted text as untrusted data. The local JSON is a reviewed configuration file. Changes to wording and structured rules require human review together. Policy investigations withhold queue contact suggestions and drafts even when a proposed lookup fails validation. Nothing is sent.

## Reproduce the comparison

```sh
export PYTHONPATH="$PWD/src"
.venv/bin/python scripts/check_retrieval.py
.venv/bin/python -m pytest -q tests/retrieval tests/ai/test_policy.py
```

[Development cases](../tests/fixtures/policy_queries.json) include the changeover, paraphrases, shipping charges, refunds and pre-policy dates. Each positive label specifies a policy, version and section.

| Mode | Right first | Right in top three | Correct abstentions |
| --- | ---: | ---: | ---: |
| Lexical | 8/13 | 8/13 | 12/12 |
| Offline vector | 13/13 | 13/13 | 12/12 |

For example, “Still awaiting pickup” reaches dispatch through a hand-written synonym. The extra coverage reflects those mappings. These are development results on three simultaneously active sections. There is no independent estimate of performance on unseen questions or a learned embedding model. Top-three coverage here measures mostly whether the right section clears the threshold. The [Phase 9.5 comparison](../reports/policy-benchmark.md) tests both modes against learned vectors on a separate question set.

The agent builds a tiny in-memory index for each lookup. Set `Tools(..., policy_mode="lexical")` or use the default `"vector"`. Both modes index headings and full passages, filter corpus and dates before ranking and exclude common out-of-scope commercial questions. Lexical search compares weighted terms and phrases. The offline test model `offline-policy-hash-v2` uses 512 normalized dimensions with four dedicated milestone features and signed hashing. Vector queries require a milestone feature. Domain vocabulary is limited and ambiguous language can still produce misses or false matches.

Cosine scores rounded to six decimals must reach 0.40. On the development set, 0.15, 0.24, 0.30 and 0.40 tied for first-hit coverage and abstentions. At 0.50 lexical coverage fell to 7/13. At 0.60 vector coverage fell to 11/13. Ties favour higher priority then stable identifiers. Up to three sections qualify. Conflicting action types or overlapping versions of the selected procedure prevent a recommendation.

## Optional PostgreSQL check

Use a dedicated demo database with pgvector installed for that PostgreSQL server and a role able to create the extension and schema. The migration enables the extension in public. Keep the connection string local. Rebuild replaces the demo table contents transactionally when the source, model, dimensions or vectors change. Running it again on the same snapshot only verifies the rows.

```sh
export PYTHONPATH="$PWD/src"
export FULFILMENT_RETRIEVAL_DSN='dbname=fulfilment_demo'
psql -X "$FULFILMENT_RETRIEVAL_DSN" -v ON_ERROR_STOP=1 -f sql/09_retrieval/migrate.sql
.venv/bin/python -m fulfilment.retrieval.postgres rebuild
.venv/bin/python -m fulfilment.retrieval.postgres check
.venv/bin/python scripts/check_retrieval.py --postgres
```

The optional adapter uses exact pgvector cosine ordering and checks ranked IDs against the local relevance filter. It verifies all stored rows against the local snapshot before returning canonical sections. This small-corpus integrity check reads the full table. An incompatible snapshot or rank disagreement raises an error. No approximate index or background service is needed.

Native checks ran with PostgreSQL 17.12 and pgvector 0.8.1 in a disposable database. The labelled queries agreed across local and SQL-backed vector search. To test the migration and an amended section, provide a separate empty database ending in `_test` with no retrieval schema. The test rolls back its transaction.

```sh
FULFILMENT_RETRIEVAL_TEST_DSN='dbname=fulfilment_test' \
  .venv/bin/python -m pytest -q tests/retrieval/test_postgres.py
```
