"""Offline procedure-set experiment. No connection to operational routing or scores."""
from dataclasses import dataclass
from datetime import date
import json
from math import isfinite
from pathlib import Path

from .corpus import Section, load_sections
from .search import Index

FIXTURES = Path(__file__).resolve().parents[3] / "tests/fixtures"
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODES = ("lexical", "vector", "dense", "graph")
LIMIT = 3
BUDGET = 1024


def label(s):
    return f"{s.policy_id}.v{s.version}.{s.section}"


@dataclass(frozen=True)
class Case:
    day: date
    question: str
    expected: frozenset[str]

    @property
    def group(self):
        return ("none", "direct", "linked")[min(len(self.expected), 2)]


def cases(dev=False):
    if dev:
        rows = json.loads((FIXTURES / "policy_queries.json").read_text())
        return [Case(date.fromisoformat(d), q, frozenset([t] if t else [])) for d, q, t in rows]
    rows = json.loads((FIXTURES / "policy_benchmark.json").read_text())
    return [Case(date.fromisoformat(r["day"]), r["question"], frozenset(r["expected"])) for r in rows]


class Replay:
    """Frozen MiniLM cosines. Targets never enter the index or query."""
    def __init__(self, sections, data):
        self.sections = tuple(sections)
        self.queries = data["queries"]
        self.weights = data["similarities"]
        n = len(self.sections)
        if (data["revision"] != REVISION or data["sections"] != [s.digest for s in sections]
                or len(self.weights) != n):
            raise ValueError("Stale policy replay")
        for row in [*self.weights, *self.queries.values()]:
            if len(row) != n or any(not isfinite(x) or abs(x) > 1 for x in row):
                raise ValueError("Invalid cosine replay")

    def search(self, query, day, mode, threshold):
        return self.rank(self.queries[query], day, mode, threshold)

    def rank(self, raw, day, mode, threshold):
        if mode not in ("dense", "graph"):
            raise ValueError("Unknown replay mode")
        ids = [i for i, s in enumerate(self.sections) if s.corpus == "demo" and s.active(day)]
        ranked = []
        for i in ids:
            score = raw[i]
            if mode == "graph":
                # One propagation step on the induced positive-cosine graph.
                # Incoming relevance cannot flow through an inactive section.
                links = [(max(0, self.weights[i][j]), raw[j]) for j in ids if j != i]
                total = sum(w for w, _ in links)
                if total:
                    score = .8 * score + .2 * sum(w * r for w, r in links) / total
            s = self.sections[i]
            if score >= threshold:
                ranked.append((-score, -s.priority, label(s), s))
        return tuple(item[-1] for item in sorted(ranked)[:LIMIT])


def load_replay():
    return Replay(load_sections(), json.loads((FIXTURES / "policy_cosines.json").read_text()))


def calibrate(replay, mode):
    # Maximise exact procedure sets on Phase 9 development data only.
    dev = cases(dev=True)
    def correct(threshold):
        return sum({label(s) for s in replay.search(c.question, c.day, mode, threshold)}
                   == c.expected for c in dev)
    return max((i / 100 for i in range(101)), key=lambda t: (correct(t), t))


def retriever(mode, replay):
    if mode in ("vector", "lexical"):
        index = Index(replay.sections)
        return lambda q, day: index.search(q, day, corpus="demo", mode=mode)
    threshold = calibrate(replay, mode)
    return lambda q, day: replay.search(q, day, mode, threshold)


def answer(hits, day, trusted):
    """A fixed extractive answer. No labels, query rewrites or generated facts."""
    active = {s.evidence_id: s for s in trusted if s.active(day) and s.corpus == "demo"}
    lines = []
    for section in hits[:LIMIT]:
        if active.get(section.evidence_id) != section:
            raise ValueError("Unsupported citation")
        line = f"[{label(section)}] {section.text}"
        if len("\n".join([*lines, line])) <= BUDGET:
            lines.append(line)
    return "\n".join(lines) or "Manual review."


def measure(case, hits, text, sections):
    """Compute complete retrieval, exact answer and relevant supported citations separately."""
    found = {label(s) for s in hits[:LIMIT]}
    passages = {f"[{label(s)}] {s.text}": label(s) for s in sections
                if s.corpus == "demo" and s.active(case.day) and s in hits[:LIMIT]}
    lines = [] if text == "Manual review." else text.splitlines()
    supported = [passages[line] for line in lines if line in passages and passages[line] in case.expected]
    exact = (len(lines) == len(supported) == len(case.expected) and set(supported) == case.expected
             and (bool(lines) or text == "Manual review."))
    return (int(bool(case.expected) and case.expected <= found), int(exact), len(supported), len(lines))
