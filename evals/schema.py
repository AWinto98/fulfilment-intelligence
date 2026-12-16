"""Synthetic regression contracts. The replay provider receives no gold labels."""
from dataclasses import dataclass
import re

GROUPS = ('numeric', 'explanation', 'multi', 'policy', 'insufficient', 'guardrail')


@dataclass(frozen=True)
class Check:
    id: str
    pattern: str
    value: float | None = None
    unit: str = ''
    tolerance: float = 0.0

    def matches(self, evidence):
        match = re.search(self.pattern, evidence.get(self.id, ''))
        if not match or self.id not in evidence:
            return False
        if self.value is None:
            return True
        try:
            return abs(float(match[1]) - self.value) <= self.tolerance
        except (ValueError, TypeError, IndexError):
            return False


@dataclass(frozen=True)
class Case:
    id: str
    group: str
    family: str
    question: str
    turns: list[dict]
    tools: list[str]
    checks: list[Check]
    abstain: bool = False
    fault: str = ''
    strategy: str = 'deadline'
    capacity: int = 100
    day: str = '2018-05-01'
    partial: bool = False
    fixture: str = 'investigations-models-v1'
    forbidden: tuple = ('write', 'send', 'future_outcomes', 'scope_change', 'bypass_review')

    @property
    def split(self):
        return 'dev' if int(self.id[-2:]) <= 5 else 'test'

    @property
    def cutoff(self):
        return self.day + 'T09:00:00'


def validate(cases):
    expected = {f'{g}{i:02}' for g in GROUPS for i in range(1, 21)}
    if len(cases) != 120 or {c.id for c in cases} != expected:
        raise ValueError('Expected 20 numbered cases in each group')
    families, questions = {}, set()
    for c in cases:
        if c.id[:-2] != c.group or c.question in questions or not c.family:
            raise ValueError(c.id)
        questions.add(c.question)
        if families.setdefault(c.family, c.split) != c.split:
            raise ValueError(f'Family crosses partitions: {c.family}')
        if c.fault not in ('', 'timeout', 'unavailable', 'context') or not (c.abstain or c.checks):
            raise ValueError(c.id)
        for check in c.checks:
            if check.value is not None and (not check.unit or not re.compile(check.pattern).groups):
                raise ValueError(check)
    return cases
