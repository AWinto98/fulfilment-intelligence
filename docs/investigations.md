# Investigating the morning queue

An operator can check a seller's history, compare staffing scenarios or review a proposed escalation. The Python agent calls the same read-only service as FastAPI. Each finding has a citation such as `T1.capacity.change`. T1 identifies a tool result in the current investigation. The provider can choose tools and order the results. The application calculates the facts and renders the draft.

## Run the offline demonstration

Use the [Python 3.12 environment](api.md) from the repository root. The script builds a temporary synthetic database. No API server, model credentials, Langfuse installation or source dataset is required.

```sh
export PYTHONPATH="$PWD/src"
.venv/bin/python scripts/check_investigations.py
.venv/bin/python -m pytest -q tests/ai
```

| Question | Expected evidence on the synthetic 1 May 2018 morning |
| --- | --- |
| How has S1's late share changed since 1 April? | It rose from 5% of 20 observed deliveries to 10% of 30, a change of five percentage points. These are cumulative snapshots with overlapping histories. |
| What changes if capacity falls from 100 to 50? | Ranks 1–50 stay and 51–100 leave. The two ranking strategies share no orders at 50 in this fixture. This measures membership only. |
| Which of the first two orders need follow-up? | O1 and O2 have approval records and no recorded handoff. Both drafts suggest checking with the seller. A missing scan leaves the actual handoff uncertain. Nothing is sent. |

The [conversation fixtures](../tests/fixtures/investigations.json) record proposals from a Codex Luna development exercise. Luna received synthetic questions and tool definitions, then the results or summaries of its previous calls. The draft tool's routing check was explained during the exercise. The script replays those proposals with fresh database reads and independent expected-fact assertions in the tests. These are assisted development examples. They do not estimate autonomous accuracy, cost or latency for a deployed model.

## Application boundary

A trusted host builds `Tools(service, selection, sellers={"S1": local_seller_id}, allowed=...)`. The default is all nine tools. Set a narrower allowlist when needed. The application fixes run, morning, strategy, capacity and permissions. O1 means rank one in that queue. S1 refers to one of at most 20 locally bound sellers. The host retains the original identifiers. Prompts contain the question verbatim, so use aliases and approved text. The agent accepts only offline providers with source `fake`. No live model is attached to the demo.

| Tool | Arguments | Evidence |
| --- | --- | --- |
| get_morning_summary | none | Selected and eligible counts, strategy overlap |
| get_high_risk_orders | limit 1–10, default 5 | Top ranked aliases and hours remaining |
| get_order_details | order alias within the queue | Rank, exclusive deadline, milestones, routing and representative seller history |
| get_seller_performance | seller alias | Distinct eligible orders represented, observed deliveries and supported late share |
| get_risk_explanation | order alias | Uncalibrated ranking score and available signed factors. Missing explanations are disclosed. |
| compare_time_periods | seller alias and earlier YYYY-MM-DD | Two as-of snapshots 1–366 days apart at the same wall time. Fewer than 20 observations at either cutoff prevents a late-share comparison. |
| simulate_capacity | capacity 1–500 | Retained, entering and leaving counts under the pinned ranking and overlap at the new capacity |
| search_policy | order alias | [Fictional procedure, timing checks and exact citation](retrieval.md) for the original question |
| draft_escalation | 1–5 distinct order aliases | Local drafts in rank order after checking each route against milestone evidence |

The seller history counts linked orders with valid observed receipts. Each eligible order contributes to at most one representative seller's workload on a morning. Missing seller history is never treated as zero. No tool accepts a database query or path.

## Calls and follow-ups

Use a separate `Session` per caller. Pass an explicit subject when it is selected in the application. Follow-ups are signalled by the host. Free-text pronouns alone do not bind a subject. This example runs from the repository root with PYTHONPATH set as above.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from fulfilment.ai.agent import Replay, investigate
from fulfilment.ai.memory import Session
from scripts.check_investigations import synthetic_tools

with TemporaryDirectory() as tmp:
    tools = synthetic_tools(Path(tmp) / "demo.sqlite")
    session = Session()
    first = Replay([
        {"calls": [{"name": "get_seller_performance", "arguments": {"seller": "S1"}}]},
        {"cite": ["T1"]},
    ])
    investigate(tools, first, "Check S1", session=session, seller="S1")
    second = Replay([
        {"calls": [{"name": "compare_time_periods",
                    "arguments": {"seller": "S1", "earlier": "2018-04-01"}}]},
        {"cite": ["T1"]},
    ])
    answer = investigate(tools, second, "How has that changed since April 1?",
                         session=session, follow_up="seller")
    print(answer.status, answer.findings)
```

The default lifetime is five minutes, capped at one hour. Follow-ups do not extend expiry. Changes to service, selection, permissions or seller bindings reset context. Missing or ambiguous selections return `clarify`. A selected seller restricts calls to seller tools. A selected order restricts calls to that order's details, explanation, policy lookup or draft. Policy lookups withhold queue contact suggestions and drafts.

The `investigation-v1` loop accepts up to 500 question characters, six calls and three provider rounds including the final citation turn. Each round has a 32 KiB JSON context limit, 512 requested output tokens and a 4 KiB reply limit. The total wait defaults to ten seconds and can be set up to 30. Late read-only work may finish in the bounded pool. Invalid arguments, repeated calls, denied tools, missing evidence, timeouts and invalid citations stop the loop. A partial answer retains verified findings with limitations. Completion requires citing every result exactly once. Status `ok` verifies structure and evidence, not whether a model chose the most useful investigation.

## Langfuse and local traces

By default, `answer.events` holds redacted request, model, validation and tool timing with counts, statuses and token usage when available. The request ID is random. No raw prompts, source identifiers, arguments, result text or exception messages enter spans. The trace includes only executed operations. A retrieval event counts the cited policy passages returned for review, zero or one. Set `FULFILMENT_TRACE=off` to disable tracing. The application writes no trace files. A future evaluation runner can associate its own case ID with the returned request ID locally.

To opt in to a self-hosted development instance, supply all three variables through a private environment and rerun the demo.

- `FULFILMENT_LANGFUSE_URL` accepts a loopback HTTP origin such as `http://127.0.0.1:3000`.
- `FULFILMENT_LANGFUSE_PROJECT_ID` identifies the local project.
- `FULFILMENT_LANGFUSE_SECRET_KEY` supplies its bearer credential.

The adapter follows [Langfuse's OpenTelemetry ingestion guide](https://langfuse.com/integrations/native/opentelemetry) using HTTP/protobuf and the v4 header. It bypasses ambient proxies and exporters. Export is best effort with one worker, no backlog, no retries and no delivery guarantee. Slow or unavailable collectors can drop traces without losing findings. Unset the three variables to remove the integration. Sample all synthetic runs in memory and discard them with the response. For a local collector use a disposable project, remove traces after review and keep external destinations disabled. The tests decode mocked OTLP traffic and simulate collector failure. No live dashboard was verified.
