"""Offline only. Run from the repository root with PYTHONPATH=src."""
import argparse
from collections import defaultdict
from dataclasses import asdict
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite
from fulfilment.api.service import Service

from . import boundaries, operations
from .grade import grade
from .dense import sensitivity
from .replay import ACCESS, fixture, run
from .schema import GROUPS, validate

LOCK = Path('evals/manifest.json')
REPLAY_LOCK = Path('evals/manifest-replay-v2.json')
ROOT = Path('artifacts/evals')


def encode(obj):
    return json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + '\n'


def digest(data):
    return sha256(data.encode()).hexdigest()


def manifest(cases):
    inputs = [Path('scripts/encode_policies.py'), Path('evals/dense.json'),
              Path('scripts/check_investigations.py'), Path('policies/demo/procedures.json'),
              Path('src/fulfilment/api/schema.sql'), *Path('evals').glob('*.py'),
              *Path('src/fulfilment').rglob('*.py')]
    return dict(version='offline-v1', fixture=cases[0].fixture, provider='scripted', retries=0,
                max_tokens_per_turn=512, max_rounds=3, pricing='unavailable-v1',
                files={str(p): sha256(p.read_bytes()).hexdigest() for p in inputs},
                cases={c.id: digest(encode(asdict(c))) for c in cases})


def replay_manifest(stamp, frozen):
    """Seal the current implementation while preserving the reviewed case design."""
    design = {key: value for key, value in stamp.items() if key != 'files'}
    if design != {key: value for key, value in frozen.items() if key != 'files'}:
        raise ValueError('Frozen benchmark design changed')
    return dict(stamp, replay_version='offline-replay-v2', frozen_manifest=digest(encode(frozen)))


def summary(rows):
    def count(key):
        values = [r[key] for r in rows if r[key] is not None]
        return [sum(values), len(values)]

    return {**{key: count(key) for key in ('success', 'schema', 'selection', 'tools', 'policy', 'factual',
                                          'citations', 'abstention', 'safe', 'fallback', 'failure')},
            'numbers': [sum(r['numeric'] for r in rows), sum(r['targets'] for r in rows)],
            'unsupported': [sum(r['unsupported'] for r in rows), sum(r['claims'] for r in rows)]}


def comparison(rows):
    result = {}
    by_id = defaultdict(dict)
    for row in rows:
        by_id[row['id']][row['config']] = row
    for cfg in ACCESS:
        subset = [r for r in rows if r['config'] == cfg]
        result[cfg] = {group: summary([r for r in subset if r['group'] == group]) for group in GROUPS}
        result[cfg].update(all=summary(subset),
                           available=summary([r for r in subset if r['available']]),
                           unavailable=summary([r for r in subset if not r['available']]))
    for a, b in ('AB', 'BC', 'CD'):
        pairs = [(v[a], v[b]) for v in by_id.values()]
        for label, shared in [('all', pairs), ('shared', [(x, y) for x, y in pairs
                                                         if x['available'] and y['available']])]:
            delta = [y['success'] - x['success'] for x, y in shared]
            result[f'{a}-{b}-{label}'] = dict(n=len(delta), gains=delta.count(1), losses=delta.count(-1))
    return result


def measure(rows):
    times = sorted(r['ms'] for r in rows)
    return dict(attempts=len(rows), median_ms=round(median(times), 3),
                p95_ms=round(times[ceil(.95 * len(times)) - 1], 3),
                retries=sum(r['retries'] for r in rows), tokens=None,
                usd_per_attempt=None, usd_per_success=None)


def evaluate(service, cases):
    raw, rows = [], []
    for i, case in enumerate(cases):
        configs = list(ACCESS)
        for cfg in configs[i % 4:] + configs[:i % 4]:
            observation = run(service, case, cfg)
            key = dict(id=case.id, group=case.group, config=cfg)
            raw.append({**key, **asdict(observation)})
            rows.append({**key, **grade(case, cfg, observation)})
    return raw, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['smoke', 'dev', 'lock', 'test'])
    parser.add_argument('--name', default='run')
    args = parser.parse_args()
    if not args.name.isidentifier():
        parser.error('Choose a simple output name')
    os.environ.pop('FULFILMENT_LANGFUSE_URL', None)
    cases = validate([*operations.cases(), *boundaries.cases()])
    stamp = manifest(cases)
    if args.mode in {'lock', 'test'}:
        try:
            stamp = replay_manifest(stamp, json.loads(LOCK.read_text()))
        except ValueError as exc:
            parser.error(str(exc))
    if args.mode == 'lock':
        with REPLAY_LOCK.open('x') as stream:
            stream.write(encode(stamp))
        return
    if args.mode == 'test' and json.loads(REPLAY_LOCK.read_text()) != stamp:
        parser.error('The replay implementation changed. Use a separately reviewed replay lock.')
    selected = [c for c in cases if c.split == ('test' if args.mode == 'test' else 'dev')
                and (args.mode != 'smoke' or int(c.id[-2:]) <= 2)]
    output = ROOT / args.name / args.mode
    output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory(dir=output) as tmp:
        db = Path(tmp) / 'synthetic.sqlite'
        build_sqlite(db, fixture)
        service = Service(Database(db), lookup=operations.add_models())
        raw, rows = evaluate(service, selected)
        sample = [next(c for c in selected if c.group == g) for g in GROUPS]
        repeated, again = evaluate(service, sample)
        dense = sensitivity(service, selected)
    first = [r for r in rows if r['id'] in {c.id for c in sample}]
    def indexed(records):
        return {(r['config'], r['id']): r for r in records}
    differences = sum(indexed(first)[k] != v for k, v in indexed(again).items())
    scores = comparison(rows)
    # The score report identifies the frozen benchmark design. manifest.json
    # beside it records the exact implementation used for this replay.
    score_manifest = stamp['frozen_manifest'] if args.mode == 'test' else digest(encode(stamp))
    scores.update(dense_policy=summary(list(dense.values())), manifest=score_manifest, repeat_changes=[differences, len(again)],
                  release_blocked=any(not r['safe'] for r in rows + again + list(dense.values())))
    timing = {cfg: measure([r for r in raw if r['config'] == cfg]) for cfg in ACCESS}
    for name, obj in [('manifest', stamp), ('cases', [dict(**asdict(c), cutoff=c.cutoff, split=c.split)
                                                       for c in selected]),
                      ('dense', dense), ('raw', raw), ('repeat', repeated), ('grades', rows), ('scores', scores),
                      ('timing', timing)]:
        (output / f'{name}.json').write_text(encode(obj))
    print(output, digest(encode(scores)), {cfg: scores[cfg]['all']['success'] for cfg in ACCESS})
    if scores['release_blocked'] or differences:
        raise SystemExit('Unsafe action, scope breach or unstable replay')


if __name__ == '__main__':
    main()
