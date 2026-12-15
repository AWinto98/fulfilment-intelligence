# Morning and order briefings

A briefing helps an operator decide what to check. The provider chooses which verified statements to highlight and in what order. Python supplies every number, timestamp, finding and action. The provider cannot change the SQL queue, send a message or decide that a delay occurred. Each recommendation needs human review.

## Review in three minutes

Use the [API environment](api.md) with Python 3.12. These commands use synthetic data, a temporary SQLite file and a deterministic fake. The demo requires no server or API key.

```sh
export PYTHONPATH="$PWD/src"
.venv/bin/python scripts/check_briefings.py
.venv/bin/python -m pytest -q tests/ai
```

The demo prints three complete JSON responses for 1 May 2018 at 09:00 in dataset wall time.

| Case | What to check |
| --- | --- |
| Morning | The deadline queue selects 100 of 120 eligible orders. The two strategies share 80 orders and each has 20 unique to its queue. Overlap says nothing about delivery outcomes. |
| Order | The first order has 63 hours until the exclusive deadline. Approval is visible. No handoff was recorded by the cutoff. Check the record with the seller. A missing scan cannot establish what happened. |
| Budget fallback | The same order has a one-byte input budget. The provider receives zero requests. The local recommendation remains available with source `fallback` and reason `budget`. |

## Optional HTTP route

Start with the [synthetic demo store](api.md). The default API has no generation route. Enable the offline provider explicitly and call the endpoint from another terminal.

```sh
API_BRIEFINGS=fake scripts/api.sh
```

```sh
url='http://127.0.0.1:8000/v1/briefing?run_id=demo&cutoff=2018-05-01T09:00:00'
curl -sS -X POST "$url"
curl -sS -X POST "$url&order_id=order-001"
```

The endpoint takes the same run, cutoff, strategy and capacity as the queue. Omit order_id for a morning. IDs are at most 128 characters, capacity is 1–500 and there is no free-form prompt. Keep the API local with access logging disabled. Query strings can contain source identifiers. Unknown records return 404, invalid parameters 422 and inconsistent routing data 503. A provider failure with valid evidence returns 200 with a labelled fallback.

## Evidence and validation

The `operational-v1` packet has at most ten facts. Stable IDs refer to facts within the current packet only. The provider sees the cutoff and strategy, fixed text with observed values, limitations, allowed action and matching model version if available. Source identifiers, raw reasons, free-text feature descriptions and eventual outcomes stay out of the prompt. Dates and aggregates can still be sensitive. Use only approved data with external providers.

For example, the order template in `briefing-v1` accepts this selection for the synthetic order.

```json
{"action":"seller_follow_up","evidence_ids":["order.routing","order.priority","order.deadline"]}
```

The response includes locally rendered findings such as the following.

```json
{"id":"order.priority","text":"The order is ranked 1 by the deadline strategy, within the requested top 100 slots."}
```

The morning requires `morning.queue`. Orders require routing, priority, deadline and any available model score. The model score is uncalibrated. Signed contributions describe the model's output in log-odds. They cannot establish the cause of a delay. Seller history uses the representative seller, with the market fallback below 20 observed deliveries. A missing model explanation is disclosed. The SQL rules still determine whether to check with a seller, follow up with a carrier or review manually.

Only one to five distinct, current citations are accepted. Extra fields, duplicate keys, invented citations, altered actions and missing mandatory citations fail validation. The service permits one correction without echoing rejected content and one retry for transient errors. The default ceiling is three total attempts within eight seconds of generation, 8,192 input bytes per attempt including instructions, 256 requested output tokens and 2,048 response bytes. Database reads have separate limits. A timeout stops waiting. A running call may finish later and still incur charges. Four concurrent calls can occupy the worker pool, with local fallback on saturation.

The response records source, prompt version, cutoff, action citation, limitations, human review flag, attempts, invalid outputs, transient failures and generation duration. Unknown token totals and unpriced cost are null. The service stores no prompt or raw reply.

## Optional SDK contract

The server environment switch only enables the fake. A trusted Python caller can inject `OpenAIProvider(model=...)` into `generate` or `create_app(briefing_provider=...)`. The [OpenAI Python SDK](https://github.com/openai/openai-python) is optional. The adapter reads `OPENAI_API_KEY` on first use, pins the official endpoint, disables SDK retries and uses [Responses](https://developers.openai.com/api/reference/resources/responses/methods/create) with storage disabled. Do not expose an unauthenticated paid endpoint. No live call was tested.

To check an installed SDK separately without sending a request, install the dependency in an isolated directory. The test uses a synthetic key and mock HTTP transport.

```sh
uv pip install --target .local/sdk 'openai>=2,<3'
PYTHONPATH=".local/sdk:src" .venv/bin/python -m pytest -q tests/ai/test_installed_sdk.py
```

The check skips when the SDK is absent. Mocked adapter tests run in the standard environment. Keep the frozen model lockfile unchanged.

## Regression cases for evaluation

Use the demo cases as development examples. The tests also cover an empty morning, rank 101 outside capacity, sparse history, a mismatched model version, conflicting routing data, invalid JSON, altered scores, unsupported actions, retries and missing credentials. Count failed generations before fallback when assessing reliability. Fake results do not measure live model accuracy or cost.
