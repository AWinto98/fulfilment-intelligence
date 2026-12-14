"""Read-only application operations shared by HTTP and future evidence tools."""
from pathlib import Path
from urllib.parse import quote

from pydantic import ValidationError

from .contracts import (Comparison, Explanation, Morning, Order, Page, Queue, Run, Scope,
                        Selection, Seller, Summary, Unavailable)
from .database import Database


class Missing(Exception):
    pass


def explanations(cache: Path | None, model: Path):
    if cache is None:
        return None
    try:
        from fulfilment.ml.explain import Lookup, version
        return Lookup(cache, model, version(model))
    except (OSError, ValueError, KeyError, TypeError, ImportError):
        return None


def _run(db, name):
    row = db.one("SELECT run_id,source,feature_hash,capacity,reentry FROM runs WHERE run_id=?", name)
    if row is None:
        raise Missing("run")
    return Run(**row)


def _context(db, scope):
    run = _run(db, scope.run_id)
    params = (scope.run_id, str(scope.cutoff))
    row = db.one("SELECT eligible FROM mornings WHERE run_id=? AND cutoff=?", *params)
    if row is None:
        raise Missing("morning")
    return run, row["eligible"], params


def _summary(run, count, selection):
    return Summary(**selection.model_dump(), eligible=count, selected=min(count, selection.capacity),
                   baseline_capacity=run.capacity, scenario=selection.capacity != run.capacity)


_ORDER_SQL = """
SELECT c.run_id,c.cutoff,c.order_id,c.deadline,c.age_hours,c.remaining_hours,c.approved_at,
       c.handoff_at,c.milestone,c.ambiguous,c.seller_count,c.seller_id,c.action,
       r.strategy,r.rank,r.score,r.reason
FROM rankings r JOIN candidates c USING(run_id,cutoff,order_id)
WHERE r.run_id=? AND r.cutoff=? AND r.strategy=?
"""


def _order(row):
    missing = {}
    for key in ("approved_at", "handoff_at"):
        if row[key] is None:
            missing[key] = "No event recorded by this cutoff."
    if row["seller_id"] is None:
        missing["seller_id"] = "No representative seller in the snapshot."
    return Order(**row, missing=missing, score_unit="points" if row["strategy"] == "milestone" else "none")


class Service:
    def __init__(self, database: Database, lookup=None):
        self.database = database
        self.lookup = lookup

    def ready(self):
        with self.database.read() as db:
            # Require an imported run and accessible views, including for empty mornings.
            return bool(db.one("""SELECT m.run_id FROM runs u JOIN mornings m USING(run_id)
                                  LEFT JOIN rankings r ON r.run_id=m.run_id AND r.cutoff=m.cutoff
                                      AND r.strategy='deadline' AND r.rank=1
                                  LEFT JOIN candidates c ON c.run_id=r.run_id AND c.cutoff=r.cutoff
                                      AND c.order_id=r.order_id
                                  WHERE m.eligible=0 OR c.order_id IS NOT NULL LIMIT 1"""))

    def runs(self, page: Page):
        with self.database.read() as db:
            return [Run(**row) for row in db.rows(
                "SELECT run_id,source,feature_hash,capacity,reentry FROM runs ORDER BY run_id LIMIT ? OFFSET ?",
                page.limit, page.offset)]

    def mornings(self, run_id: str, page: Page):
        with self.database.read() as db:
            _run(db, run_id)
            return [Morning(**row) for row in db.rows(
                "SELECT run_id,cutoff,eligible FROM mornings WHERE run_id=? ORDER BY cutoff LIMIT ? OFFSET ?",
                run_id, page.limit, page.offset)]

    def summary(self, selection: Selection):
        with self.database.read() as db:
            run, count, _ = _context(db, selection)
            return _summary(run, count, selection)

    def queue(self, selection: Selection, page: Page):
        with self.database.read() as db:
            run, count, params = _context(db, selection)
            summary = _summary(run, count, selection)
            rows = db.rows(_ORDER_SQL + " AND r.rank>? AND r.rank<=? ORDER BY r.rank LIMIT ?",
                           *params, selection.strategy, page.offset, selection.capacity, page.limit)
            if len(rows) != min(page.limit, max(0, summary.selected - page.offset)):
                raise RuntimeError("Inconsistent queue")
            return Queue(**summary.model_dump(), **page.model_dump(), orders=[_order(row) for row in rows])

    def _detail(self, selection, order_id):
        with self.database.read() as db:
            run, _, params = _context(db, selection)
            row = db.one(_ORDER_SQL + " AND r.order_id=?", *params, selection.strategy, order_id)
            if row is None:
                raise Missing("order")
            return run, _order(row)

    def order(self, selection: Selection, order_id: str):
        return self._detail(selection, order_id)[1]

    def seller(self, scope: Scope, seller_id: str):
        with self.database.read() as db:
            _, _, params = _context(db, scope)
            rows = db.rows(
                """SELECT seller_n,seller_rate,market_rate,count(*) AS orders
                   FROM candidates WHERE run_id=? AND cutoff=? AND seller_id=?
                   GROUP BY seller_n,seller_rate,market_rate LIMIT 2""", *params, seller_id)
            if not rows:
                raise Missing("seller")
            if len(rows) != 1:
                raise RuntimeError("Inconsistent seller history")
            row = rows[0]
            supported = row["seller_n"] >= 20
            return Seller(run_id=scope.run_id, cutoff=scope.cutoff, seller_id=seller_id,
                          observed_deliveries=row["seller_n"], late_share=row["seller_rate"] if supported else None,
                          market_share_late=row["market_rate"], representative_orders=row["orders"],
                          missing_reason=None if supported else "Fewer than 20 observed deliveries. Market rate used.")

    def comparison(self, selection: Selection):
        with self.database.read() as db:
            run, count, params = _context(db, selection)
            shared = db.one("""SELECT count(*) AS n FROM rankings a JOIN rankings b
                               USING(run_id,cutoff,order_id)
                               WHERE a.run_id=? AND a.cutoff=? AND a.strategy='deadline'
                                 AND b.strategy='milestone' AND a.rank<=? AND b.rank<=?""",
                            *params, selection.capacity, selection.capacity)["n"]
            n = min(count, selection.capacity)
            return Comparison(run_id=run.run_id, cutoff=selection.cutoff, eligible=count,
                              baseline_capacity=run.capacity, capacity=selection.capacity, selected_per_strategy=n,
                              shared_orders=shared, deadline_only=n-shared, milestone_only=n-shared,
                              scenario=selection.capacity != run.capacity)

    def explanation(self, selection: Selection, order_id: str):
        run, item = self._detail(selection, order_id)
        missing = Unavailable(text="Model explanation unavailable. " + item.reason)
        if self.lookup is None:
            return missing
        expected = self.lookup.expected
        if (expected.run_id, expected.source, expected.feature_hash) != (run.run_id, run.source, run.feature_hash):
            return missing
        raw = self.lookup.get(item.cutoff.isoformat(), order_id, item.reason)
        try:
            explanation = Explanation.model_validate(raw)
        except ValidationError:
            return missing
        if (explanation.order_id != item.order_id or explanation.cutoff != item.cutoff
                or explanation.deadline != item.deadline
                or explanation.version.model_dump(by_alias=True) != vars(expected)):
            return missing
        ref = "/".join(quote(s, safe="") for s in (run.run_id, item.cutoff.isoformat(), order_id))
        factors = (*explanation.factors, explanation.increasing, explanation.decreasing)
        if any(f and f.evidence_ref != ref for f in factors):
            return missing
        return explanation
