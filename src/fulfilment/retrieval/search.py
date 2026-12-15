"""Offline section retrieval using a lexical baseline or feature hashing."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from math import sqrt
import re

from .corpus import Section


MODEL = "offline-policy-hash-v2"
DIMENSIONS = 512
MINIMUM_SIMILARITY = 0.40
MAX_RESULTS = 3

_WORDS = re.compile(r"[^\W\d_]+")
_GENERIC = frozenset("""
    a about action after ago am an and any approval approve approved are as
    at be before by can case
    carrier check clear could cutoff day deadline delay delivery did do does
    due evidence flagged for follow from had has have he her here him his
    hour hours how i if in is it its late me milestone milestones more most
    my no not of on one or order orders our please policies policy procedure
    procedures question record recorded records remain request requirements
    resolve review rule rules says section seller send should so status than
    that the their them then there these they this time to under up update us
    was we were what when where which who will with without would you your handoff
    manual contact
""".split())
_LEXICAL_PHRASES = frozenset({
    "no handoff", "missing handoff", "unclear handoff",
    "ambiguous handoff", "unclear milestones", "in transit",
})
_ALIASES = {
    "dispatched": "dispatch", "dispatching": "dispatch",
    "ship": "dispatch", "shipped": "dispatch",
    "enroute": "transit",
}
_CORE_FEATURES = ("dispatch", "transit", "missing_handoff", "unclear_handoff")
_PHRASES = (
    (re.compile(r"\b(?:tracking update|check tracking|track (?:the )?(?:order|parcel))\b"), "transit"),
    (re.compile(r"\b(?:seller follow up|follow up with (?:the )?seller)\b"), "dispatch"),
    (re.compile(r"\b(?:carrier follow up|follow up with (?:the )?carrier)\b"), "transit"),
    (re.compile(r"\b(?:pre handoff|(?:no|missing|without|unrecorded) (?:a )?"
                r"(?:recorded |visible )?(?:carrier )?handoff|"
                r"(?:carrier )?handoff (?:is |was )?(?:missing|unrecorded|not recorded)|"
                r"(?:awaiting|waiting for) (?:pickup|collection)|"
                r"(?:not|never) (?:yet )?(?:shipped|dispatched))\b"), "missing_handoff"),
    (re.compile(r"\b(?:(?:ambiguous|unclear|uncertain|conflicting|contradictory) "
                r"(?:carrier )?(?:handoff|milestones?|records)|(?:handoff|milestones?|records) "
                r"(?:evidence )?(?:is |was |are |were )?(?:flagged as )?"
                r"(?:ambiguous|unclear|uncertain|conflicting|contradictory))\b"), "unclear_handoff"),
    (re.compile(r"\b(?:en route|on the way|in transit|"
                r"(?:recorded|confirmed) (?:carrier )?handoff|"
                r"(?:carrier )?handoff (?:is |was )?(?:recorded|confirmed)|"
                r"(?:after|once|already) (?:shipped|dispatched)|"
                r"picked up by (?:the )?carrier|carrier (?:has )?collected)\b"), "transit"),
)


def _terms(text: str) -> list[str]:
    return _WORDS.findall(re.sub(r"\bhand[-‐‑ ]off\b", "handoff", text.casefold()))


def _features(text: str, *, vector: bool) -> dict[str, float]:
    words = _terms(text)
    if vector:
        normalized = " ".join(words)
        for pattern, replacement in _PHRASES:
            normalized = pattern.sub(replacement, normalized)
        words = [_ALIASES.get(word, word) for word in normalized.split()]
    features = {word: 1.5 if "_" in word else 1.0 for word in words if word not in _GENERIC}
    if not vector:
        for phrase in ("carrier handoff recorded", "carrier follow up"):
            if f" {phrase} " in f" {' '.join(words)} ":
                features[phrase] = 1.0
        for first, second in zip(words, words[1:]):
            phrase = f"{first} {second}"
            if phrase in _LEXICAL_PHRASES or (first in features and second in features):
                features[phrase] = 1.0
    return features


def _length(values: Iterable[float]) -> float:
    return sqrt(sum(value * value for value in values))


def _cosine(query: Mapping[str, float], document: Mapping[str, float]) -> float:
    if not query or not document:
        return 0.0
    numerator = sum(weight * document.get(feature, 0.0) for feature, weight in query.items())
    return numerator / (_length(query.values()) * _length(document.values()))


def embed(text: str) -> tuple[float, ...]:
    """Return the deterministic, unit-length test embedding, or a zero vector."""
    values = [0.0] * DIMENSIONS
    for feature, weight in _features(text, vector=True).items():
        if feature in _CORE_FEATURES:
            values[_CORE_FEATURES.index(feature)] = weight
        else:
            hashed = sha256(feature.encode("utf-8")).digest()
            width = DIMENSIONS - len(_CORE_FEATURES)
            position = len(_CORE_FEATURES) + int.from_bytes(hashed[:4], "big") % width
            values[position] += weight if hashed[4] & 1 else -weight
    length = _length(values)
    if length:
        return tuple(value / length for value in values)
    return tuple(values)


def _document(section: Section) -> str:
    return f"{section.heading}\n{section.text}"


@dataclass(frozen=True)
class _Entry:
    section: Section
    lexical: dict[str, float]
    vector: tuple[float, ...]


class Index:
    """Search a fixed snapshot of policy sections."""

    def __init__(self, sections: Iterable[Section]) -> None:
        self._sections = tuple(sections)
        self._entries = tuple(
            _Entry(section, _features(_document(section), vector=False), self.vector(section))
            for section in self._sections
        )

    @property
    def sections(self) -> tuple[Section, ...]:
        return self._sections

    @staticmethod
    def vector(section: Section) -> tuple[float, ...]:
        return embed(_document(section))

    def search(
        self, query: str, day: date, *, corpus: str, mode: str = "vector"
    ) -> tuple[Section, ...]:
        # Only operational milestone questions are covered by these demo procedures.
        if mode not in ("vector", "lexical"):
            raise ValueError("Unknown retrieval mode")
        if set(_terms(query)) & {"refund", "refunds", "return", "returns", "price", "cost",
                                 "fees", "fee", "address", "commission", "discount", "payment"}:
            return ()
        if mode == "vector":
            query_vector = embed(query)
            if not any(query_vector[:len(_CORE_FEATURES)]):
                return ()
        else:
            query_lexical = _features(query, vector=False)

        ranked = []
        for entry in self._entries:
            section = entry.section
            if section.corpus != corpus or not section.active(day):
                continue
            if mode == "vector":
                similarity = sum(left * right for left, right in zip(query_vector, entry.vector))
            else:
                similarity = _cosine(query_lexical, entry.lexical)
            score = round(similarity, 6)
            if score >= MINIMUM_SIMILARITY:
                ranked.append((-score, -section.priority, section.policy_id, section.version,
                               section.section, section.evidence_id, section))
        ranked.sort(key=lambda row: row[:-1])
        return tuple(row[-1] for row in ranked[:MAX_RESULTS])
