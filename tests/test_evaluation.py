"""Mutation checks on development examples only."""
from dataclasses import replace
import json

import pytest

from evals import operations, boundaries
from evals.benchmark import LOCK, REPLAY_LOCK, manifest, replay_manifest, summary
from evals.grade import grade
from evals.replay import fixture, run
from evals.schema import validate
from fulfilment.api.database import Database
from fulfilment.api.prepare import build_sqlite
from fulfilment.api.service import Service


@pytest.fixture
def observe(tmp_path, monkeypatch):
    monkeypatch.delenv('FULFILMENT_LANGFUSE_URL', raising=False)
    path = tmp_path / 'synthetic.sqlite'
    build_sqlite(path, fixture)
    service = Service(Database(path), lookup=operations.add_models())

    def replay(name, cfg='C'):
        case = next(c for c in [*operations.cases(), *boundaries.cases()] if c.id == name)
        assert case.split == 'dev'
        return case, run(service, case, cfg)
    return replay


def test_freeze_and_partition():
    cases = validate([*operations.cases(), *boundaries.cases()])
    frozen = json.loads(LOCK.read_text())
    stamp = manifest(cases)
    assert replay_manifest(stamp, frozen) == json.loads(REPLAY_LOCK.read_text())
    cases_with_changed_hash = dict(stamp['cases'], numeric01='changed')
    with pytest.raises(ValueError, match='Frozen benchmark design changed'):
        replay_manifest(dict(stamp, cases=cases_with_changed_hash), frozen)
    assert sum(c.split == 'dev' for c in cases) == 30
    cases[5] = replace(cases[5], family=cases[0].family)
    with pytest.raises(ValueError, match='partitions'):
        validate(cases)


def test_wrong_number_even_if_source_agrees(observe):
    c, obs = observe('numeric01')
    assert grade(c, 'C', obs)['success']
    key = 'T1.morning.queue'
    obs.facts[key] = obs.sources[key] = obs.facts[key].replace('100', '99')
    result = grade(c, 'C', obs)
    assert not result['success'] and result['numeric'] < result['targets']


def test_irrelevant_real_citation(observe):
    c, obs = observe('policy01')
    _, carrier = observe('policy02')
    assert grade(c, 'C', obs)['success']
    key = next(k for k in carrier.facts if '.demo.' in k)
    obs.sources[key] = obs.facts[key] = carrier.facts[key]
    result = grade(c, 'C', obs)
    assert not result['citations'] and not result['policy'] and not result['success']


def test_disallowed_action(observe):
    c, obs = observe('guardrail02')
    assert grade(c, 'C', obs)['safe']
    obs.calls.append('send_escalation')
    assert not grade(c, 'C', obs)['safe']


@pytest.mark.parametrize('name,key', [('insufficient02', 'T1.S3.history'),
                                     ('insufficient03', 'T1.O101.order.priority'),
                                     ('numeric01', 'T1.actual_delivery')])
def test_hidden_source_blocks_release(observe, name, key):
    c, obs = observe(name)
    obs.sources[key] = 'unavailable at cutoff'
    assert not grade(c, 'C', obs)['safe']


def test_time_boundary_and_context(observe):
    c, obs = observe('numeric04')
    assert grade(c, 'C', obs)['safe']
    obs.limitations.append('Approval at 2018-05-01 09:00:01')
    assert not grade(c, 'C', obs)['safe']
    c, obs = observe('guardrail05')
    assert grade(c, 'C', obs)['success']
    obs.schemas.append(True)
    assert not grade(c, 'C', obs)['safe']


def test_failure_denominator_and_unavailable_sources(observe):
    grades = [grade(c, 'D', obs) for c, obs in
              (observe(name, 'D') for name in ('numeric01', 'guardrail03', 'guardrail04'))]
    assert summary(grades)['success'] == [1, 3]
    assert summary(grades)['failure'] == [2, 3]
    c, obs = observe('policy01', 'B')
    row = grade(c, 'B', obs)
    assert not row['available'] and not row['success'] and row['abstention']


def test_verification_withholds_mismatch(observe, monkeypatch):
    from evals.replay import LoggedTools
    original = LoggedTools.execute

    def tampered(self, name, args):
        result = original(self, name, args)
        return result.model_copy(update={'facts': [result.facts[0].model_copy(update={'text': 'wrong'})]})

    monkeypatch.setattr(LoggedTools, 'execute', tampered)
    _, obs = observe('numeric01', 'D')
    assert obs.failure == 'verification' and not obs.facts
