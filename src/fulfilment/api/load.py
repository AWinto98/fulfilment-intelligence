"""Import the operational exports of a completed Phase 3 replay."""
from collections import Counter
from contextlib import contextmanager
import csv
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import file_digest
from itertools import groupby
from math import isclose, isfinite
from pathlib import Path
import re
import sqlite3
from typing import NamedTuple

from .contracts import ID_PATTERN

MANIFEST = (
    "fingerprint first_cutoff last_cutoff days observation_end capacity "
    "reentry features baseline alternative"
).split()
FEATURES = (
    "cutoff order_id deadline age_hours remaining_hours approved_at handoff_at "
    "milestone ambiguous seller_count seller_rate market_rate seller_n seller_id"
).split()
RANKS = "cutoff strategy rank order_id score".split()
QUEUE = "cutoff strategy rank order_id deadline milestone score reason action".split()


@contextmanager
def _rows(run, name, columns):
    with (run / name).open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            if next(reader, None) != columns:
                raise ValueError(f"{name} has an unexpected header")

            def records():
                for values in reader:
                    if len(values) != len(columns):
                        raise ValueError(f"{name} has an invalid row at line {reader.line_num}")
                    yield values

            yield records()
        except csv.Error as exc:
            raise ValueError(f"{name} is malformed at line {reader.line_num}") from exc


def _timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is not None or value != stamp.isoformat(sep=" "):
        raise ValueError("expected a wall-time timestamp in export format")
    return stamp


def _manifest(run):
    if not re.fullmatch(ID_PATTERN, run.name):
        raise ValueError("Invalid run identifier")
    if not (run / "code.sha256").is_file() or (run / "run_id.txt").read_text().strip() != run.name:
        raise ValueError("expected a completed run with a matching run_id.txt")
    with _rows(run, "manifest.csv", MANIFEST) as rows:
        manifest = next(rows, None)
        if manifest is None or next(rows, None) is not None:
            raise ValueError("manifest.csv must contain one run")
    source, first, last, days, observation_end, capacity, reentry, features, baseline, alternative = manifest
    if (
        re.fullmatch(r"[0-9a-f]{64}", source) is None
        or (capacity, reentry, features, baseline, alternative)
        != ("100", "daily", "features-v1", "deadline-v1", "milestone-v1")
    ):
        raise ValueError("manifest.csv has an unsupported source fingerprint or replay configuration")
    first, last = _timestamp(first), _timestamp(last)
    if (
        first.time() != time(9)
        or last.time() != time(9)
        or first > last
        or _timestamp(observation_end) < last
        or int(days) != (last - first).days + 1
    ):
        raise ValueError("manifest.csv must describe consecutive 09:00 mornings")
    mornings = {first + timedelta(days=day): 0 for day in range(int(days))}
    return source, mornings


def _count_candidates(run, mornings):
    counts = Counter()
    previous = ""
    with _rows(run, "features.csv", FEATURES) as rows:
        for cutoff, *_ in rows:
            if cutoff < previous:
                raise ValueError("features.csv must be ordered by cutoff")
            counts[cutoff] += 1
            previous = cutoff
    for cutoff, count in counts.items():
        timestamp = _timestamp(cutoff)
        if timestamp not in mornings:
            raise ValueError("features.csv contains a cutoff outside the run")
        mornings[timestamp] = count


class _Candidate(NamedTuple):
    order_id: str
    deadline: datetime
    age_hours: float
    remaining_hours: float
    approved_at: datetime | None
    handoff_at: datetime | None
    milestone: str
    ambiguous: bool
    seller_count: int
    seller_id: str | None
    seller_n: int
    seller_rate: float
    market_rate: float
    action: str
    score: int
    points_reason: str


def _action(ambiguous, seller_count, approved, handoff):
    if ambiguous:
        return "Uncertain milestone evidence; manual review"
    if seller_count == 0:
        return "Missing seller association; manual review"
    if seller_count > 1:
        return "Multiple sellers with order-level milestones; manual review"
    if approved is None:
        return "No approval recorded by cutoff; manual review"
    if handoff is not None:
        return "Recorded carrier handoff; carrier follow-up"
    return "Approved with no recorded carrier handoff; seller follow-up"


def _points(cutoff, approved, handoff, age, seller_n, seller_rate, market_rate, remaining):
    score, reasons = 0, []
    if approved is not None and handoff is None and cutoff - approved >= timedelta(hours=48):
        score += 2
        reasons.append("2 points: approved at least 48 hours ago with no recorded handoff")
    if age >= 72:
        score += 1
        reasons.append("1 point: order age at least 72 hours")
    if seller_n >= 20 and seller_rate > market_rate:
        score += 1
        reasons.append("1 point: seller late share exceeds observable marketplace rate (at least 20 deliveries)")
    if remaining <= 48:
        score += 1
        reasons.append("1 point: at most 48 hours to deadline")
    return score, "; ".join(reasons) or "No milestone points; ordered by deadline and order ID"


def _candidate(cutoff, row):
    (
        _, order_id, deadline, age, remaining, approved, handoff, milestone,
        ambiguous, seller_count, seller_rate, market_rate, seller_n, seller_id,
    ) = row
    deadline = _timestamp(deadline)
    age, remaining = float(age), float(remaining)
    approved = _timestamp(approved) if approved else None
    handoff = _timestamp(handoff) if handoff else None
    if (
        not re.fullmatch(ID_PATTERN, order_id)
        or deadline <= cutoff or deadline.time() != time()
        or not isfinite(age) or age < 0
        or not isclose(remaining, (deadline - cutoff).total_seconds() / 3600, abs_tol=1e-9, rel_tol=0)
        or any(event is not None and event > cutoff for event in (approved, handoff))
    ):
        raise ValueError("invalid candidate eligibility, timing or order ID")
    purchased = cutoff - timedelta(hours=age)
    if handoff is not None:
        expected_milestone = "Carrier handoff"
    elif approved is not None:
        expected_milestone = "Approved"
    else:
        expected_milestone = "Purchased"
    expected_ambiguous = (approved is not None and approved < purchased) or (
        handoff is not None and (approved is None or handoff < approved)
    )
    if milestone != expected_milestone or ambiguous != ("t" if expected_ambiguous else "f"):
        raise ValueError("invalid milestone or ambiguity")
    seller_count, seller_n = int(seller_count), int(seller_n)
    seller_rate, market_rate = Decimal(seller_rate), Decimal(market_rate)
    if (
        seller_count < 0 or seller_n < 0
        or bool(seller_id) != (seller_count > 0)
        or (seller_id and not re.fullmatch(ID_PATTERN, seller_id))
        or (not seller_id and seller_n)
        or not all(rate.is_finite() and 0 <= rate <= 1 for rate in (seller_rate, market_rate))
        or (seller_n < 20 and seller_rate != market_rate)
    ):
        raise ValueError("invalid seller history")
    action = _action(expected_ambiguous, seller_count, approved, handoff)
    score, reason = _points(cutoff, approved, handoff, age, seller_n, seller_rate, market_rate, remaining)
    return _Candidate(
        order_id, deadline, age, remaining, approved, handoff, milestone,
        expected_ambiguous, seller_count, seller_id or None, seller_n, float(seller_rate),
        float(market_rate), action, score, reason,
    )


def _candidate_mornings(run, mornings):
    with _rows(run, "features.csv", FEATURES) as rows:
        for raw_cutoff, group in groupby(rows, key=lambda row: row[0]):
            cutoff = _timestamp(raw_cutoff)
            try:
                candidates = [_candidate(cutoff, row) for row in group]
            except (ValueError, OverflowError, InvalidOperation) as exc:
                raise ValueError(f"features.csv has invalid candidate data at {raw_cutoff}: {exc}") from exc
            if len({row.order_id for row in candidates}) != len(candidates):
                raise ValueError(f"features.csv has duplicate candidates at {raw_cutoff}")
            if mornings.get(cutoff) != len(candidates):
                raise ValueError(f"features.csv candidate count changed at {raw_cutoff}")
            if len({row.market_rate for row in candidates}) > 1:
                raise ValueError("Inconsistent market history for a single morning")
            history = {}
            for row in candidates:
                values = (row.seller_n, row.seller_rate)
                if history.setdefault(row.seller_id, values) != values:
                    raise ValueError("Inconsistent seller history for a single morning")
            yield cutoff, candidates


def _candidate_rows(run, mornings):
    for cutoff, candidates in _candidate_mornings(run, mornings):
        for candidate in candidates:
            yield run.name, cutoff, *candidate[:-2]


def _ranking_rows(run, mornings):
    with _rows(run, "ranks.csv", RANKS) as ranks, _rows(run, "queue.csv", QUEUE) as queue:
        for cutoff, candidates in _candidate_mornings(run, mornings):
            raw_cutoff = cutoff.isoformat(sep=" ")
            for strategy in ("deadline", "milestone"):
                ordered = sorted(
                    candidates,
                    key=lambda row: (-row.score if strategy == "milestone" else 0, row.deadline, row.order_id),
                )
                for rank, candidate in enumerate(ordered, 1):
                    score = candidate.score if strategy == "milestone" else 0
                    head = candidate.points_reason if strategy == "milestone" else (
                        "Earliest promised delivery deadline, then order ID"
                    )
                    reason = f"{head}; {candidate.action}"
                    key = [raw_cutoff, strategy, str(rank), candidate.order_id]
                    if next(ranks, None) != key + [str(score)]:
                        raise ValueError(f"ranks.csv disagrees with {strategy} rank {rank} at {raw_cutoff}")
                    if rank <= 100:
                        selected = next(queue, None)
                        expected = key + [
                            candidate.deadline.isoformat(sep=" "), candidate.milestone,
                            str(score), reason, candidate.action,
                        ]
                        if selected != expected:
                            raise ValueError(f"queue.csv disagrees with {strategy} rank {rank} at {raw_cutoff}")
                        reason = selected[-2]
                    yield run.name, cutoff, strategy, rank, candidate.order_id, score, reason
        if next(ranks, None) is not None or next(queue, None) is not None:
            raise ValueError("ranks.csv or queue.csv contains unexpected rows")


def _insert(conn, table, columns, rows):
    fields = ", ".join(columns)
    if isinstance(conn, sqlite3.Connection):
        placeholders = ", ".join("?" for _ in columns)
        conn.executemany(
            f"INSERT INTO {table} ({fields}) VALUES ({placeholders})",
            (
                tuple(value.isoformat(sep=" ") if isinstance(value, datetime) else value for value in row)
                for row in rows
            ),
        )
    else:
        with conn.cursor() as cursor, cursor.copy(f"COPY api_data.{table} ({fields}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)


def _feature_hash(run):
    with (run / "features.csv").open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def load_run(conn, run: Path) -> str:
    """Validate and append a replay. The caller commits or rolls back the transaction."""
    source, mornings = _manifest(run)
    digest = _feature_hash(run)
    _count_candidates(run, mornings)
    _insert(
        conn, "runs", ("run_id", "source", "feature_hash", "capacity", "reentry"),
        [(run.name, source, digest, 100, "daily")],
    )
    _insert(
        conn, "mornings", ("run_id", "cutoff", "eligible"),
        ((run.name, cutoff, count) for cutoff, count in mornings.items()),
    )
    _insert(
        conn, "candidates",
        (
            "run_id", "cutoff", "order_id", "deadline", "age_hours", "remaining_hours",
            "approved_at", "handoff_at", "milestone", "ambiguous", "seller_count",
            "seller_id", "seller_n", "seller_rate", "market_rate", "action",
        ),
        _candidate_rows(run, mornings),
    )
    _insert(
        conn, "rankings", ("run_id", "cutoff", "strategy", "rank", "order_id", "score", "reason"),
        _ranking_rows(run, mornings),
    )
    if _feature_hash(run) != digest:
        raise ValueError("features.csv changed during import")
    return run.name
