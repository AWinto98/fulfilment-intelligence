# Local investigation traces

An investigation records its request, scripted model turns, validation checks, tool calls and policy retrieval under one random request ID. On export, the request ID is the OTLP trace ID. Spans contain fixed operation names, the `investigation-v1` prompt version, bounded counts, timestamps, status and failure category. Model spans include usage when the provider reports it. The retrieval count is the number of policy passages presented for review. For a policy lookup, the tool and retrieval spans overlap because the lookup is performed by the tool.

No prompts, raw provider replies, findings, exception text, scope IDs, order aliases, seller aliases or tool arguments are exported. The only evaluation identifiers in a span are its synthetic case ID and the A–D benchmark configuration. Both labels are filterable metadata in Langfuse. A production investigation has neither evaluation label. IDs and timestamps in the trace index vary on each run.

## Compare configurations offline

Use the [API environment](api.md) from the repository root. This command runs the 30 Phase 10 development cases once under each configuration, rotating configuration order across cases. It uses synthetic SQLite and a scripted provider.

```sh
PYTHONPATH=src .venv/bin/python -m evals.telemetry --name langfuse_local
```

In `artifacts/evals/langfuse_local/telemetry/`, `traces.json` joins case ID and configuration to the request or trace ID. `comparison.json` summarizes median and p95 latency across all attempts and across successful attempts. The timed interval covers evaluation setup for the attempt, the investigation and D's repeat reads and policy quote verification. It excludes grading and collector I/O. The comparison also records retries and scripted model attempts. The scripted provider incurs zero provider charges and supplies no token usage. Live token usage and costs per attempted or successful investigation are unavailable and recorded as `null`. Local compute and collector costs are outside that zero provider charge.

Use `--case policy01 --config D` to follow a policy lookup that includes source verification. Repeat `--case` or `--config` to select more entries. Use a fresh `--name` for every run. The trace replay writes only its ignored telemetry directory and leaves the reviewed evaluation and grading reports as they are.

## Export to a local Langfuse instance

Supply these in a private environment for a disposable synthetic project.

- `FULFILMENT_LANGFUSE_URL` is a loopback HTTP origin such as `http://127.0.0.1:3000`.
- `FULFILMENT_LANGFUSE_PROJECT_ID` is the local project ID.
- `FULFILMENT_LANGFUSE_SECRET_KEY` is the local project's secret key.

```sh
PYTHONPATH=src .venv/bin/python -m evals.telemetry --name langfuse_policy --case policy01 --config D --export
```

Search the local collector for the ID in `traces.json`. The root should parent the model, guardrail, policy tool and retriever spans. The last child is `source_verification`. Setting the variables also enables best-effort export from the standard investigation entry point. The replay CLI requires `--export` explicitly. The adapter uses bearer-authenticated HTTP/protobuf and bypasses ambient proxies and exporters. The Jaeger Compose profile runs separately from this adapter. [Langfuse OTLP integration guide](https://langfuse.com/integrations/native/opentelemetry)

For a local synthetic review, sample all selected attempts and keep the project and trace index for at most seven days. Delete them earlier after review. Apply that retention limit manually. Keep external forwarding disabled. The adapter accepts only loopback destinations. Export uses one worker with a 50 ms socket timeout, no backlog and no retries. Slow or unavailable collectors can drop traces and the trace index does not confirm delivery. Unset the three Langfuse variables to stop export, or set `FULFILMENT_TRACE=off` to disable recording and export together. When recording is disabled, the replay still reports timing and leaves trace IDs and model span counts unavailable.

## Verify the wire payload locally

```sh
.venv/bin/python -m pytest -q tests/ai/test_tracing.py tests/test_evaluation_telemetry.py
```

The tests decode OTLP posted to a disposable loopback HTTP receiver, check parentage and redaction and confirm a refused collector connection preserves the investigation response. They verify the transport and metadata that a Langfuse collector receives. A Langfuse dashboard was unavailable for this check.
