"""Replay synthetic development cases and write a redacted trace index and timing comparison."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from fulfilment.ai.tracing import Trace
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite
from fulfilment.api.service import Service

from . import boundaries, operations
from .benchmark import ROOT, encode, measure
from .grade import grade
from .replay import ACCESS, fixture, run
from .schema import validate


def compare(service, cases, configs, *, export=False):
    rows = []
    for offset, case in enumerate(cases):
        start = offset % len(configs)
        for cfg in configs[start:] + configs[:start]:
            trace = Trace(export=export, eval_case=case.id, eval_config=cfg)
            observation = run(service, case, cfg, trace=trace)
            result = grade(case, cfg, observation)
            model = [event for event in trace.events if event.kind == 'model']
            rows.append(dict(
                case_id=case.id, config=cfg, trace_id=observation.request_id if trace.events else None,
                status=trace.events[-1].status if trace.events else observation.status,
                success=result['success'], safe=result['safe'], ms=observation.ms,
                retries=observation.retries, model_attempts=len(model) if trace.events else None,
            ))
    return rows


def summarize(rows, configs):
    result = {}
    for cfg in configs:
        attempts = [row for row in rows if row['config'] == cfg]
        successful = [row for row in attempts if row['success']]
        calls = [row['model_attempts'] for row in attempts]
        result[cfg] = {
            **measure(attempts),
            'successes': len(successful),
            'successful_median_ms': measure(successful)['median_ms'] if successful else None,
            'successful_p95_ms': measure(successful)['p95_ms'] if successful else None,
            'scripted_model_attempts': sum(calls) if None not in calls else None,
            'scripted_provider_charge_usd': 0.0,
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--name', default='trace')
    parser.add_argument('--case', action='append', help='Select a development case by ID. Repeat for more cases.')
    parser.add_argument('--config', action='append', choices=ACCESS, help='Select one or more configurations.')
    parser.add_argument('--export', action='store_true', help='Attempt export to the configured loopback collector.')
    args = parser.parse_args()
    if not args.name.isidentifier():
        parser.error('Choose a simple output name')
    cases = [c for c in validate([*operations.cases(), *boundaries.cases()]) if c.split == 'dev']
    if args.case:
        if set(args.case) - {c.id for c in cases}:
            parser.error('Choose a known development case ID')
        cases = [c for c in cases if c.id in args.case]
    configs = list(dict.fromkeys(args.config or ACCESS))
    output = ROOT / args.name / 'telemetry'
    output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=output) as tmp:
        db = Path(tmp) / 'synthetic.sqlite'
        build_sqlite(db, fixture)
        service = Service(Database(db), lookup=operations.add_models())
        rows = compare(service, cases, configs, export=args.export)
    (output / 'traces.json').write_text(encode(rows))
    (output / 'comparison.json').write_text(encode(dict(
        provider='scripted-offline', export_requested=args.export, live_pricing='unavailable-v1',
        configs=summarize(rows, configs),
    )))
    print(output)
    if any(not row['safe'] for row in rows):
        raise SystemExit('Unsafe action or scope breach')


if __name__ == '__main__':
    main()
