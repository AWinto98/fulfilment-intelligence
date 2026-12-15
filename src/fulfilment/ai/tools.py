"""Read-only operations. Only the application supplies scope and identifier bindings."""
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, ValidationError

from fulfilment.api.contracts import Contract, Page, Selection
from fulfilment.api.service import Missing, Service
from .evidence import Fact, packet
from .trend import compare

OrderAlias = Annotated[str, Field(pattern=r"^O[1-9][0-9]{0,2}$")]
SellerAlias = Annotated[str, Field(pattern=r"^S[1-9][0-9]{0,2}$")]


class Empty(Contract):
    pass


class Top(Contract):
    limit: int = Field(default=5, ge=1, le=10, strict=True)


class OrderRef(Contract):
    order: OrderAlias


class SellerRef(Contract):
    seller: SellerAlias


class Period(SellerRef):
    earlier: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


class Capacity(Contract):
    capacity: int = Field(ge=1, le=500, strict=True)


class Draft(Contract):
    orders: list[OrderAlias] = Field(min_length=1, max_length=5)



REGISTRY = {
    "get_morning_summary": Empty,
    "get_high_risk_orders": Top,
    "get_order_details": OrderRef,
    "search_policy": OrderRef,
    "get_seller_performance": SellerRef,
    "get_risk_explanation": OrderRef,
    "compare_time_periods": Period,
    "simulate_capacity": Capacity,
    "draft_escalation": Draft,
}


class Result(Contract):
    status: Literal["ok", "missing", "invalid", "denied", "unavailable"] = "ok"
    facts: list[Fact] = Field(default_factory=list, max_length=12)
    limitations: list[str] = Field(default_factory=list)
    draft: bool = False


class Tools:
    """O1 means rank 1 in this queue. Seller aliases are bound by the host."""

    def __init__(self, service: Service, selection: Selection, *, sellers=None, allowed=None,
                 policy_mode: Literal["lexical", "vector"] = "vector"):
        self.policy_mode = policy_mode
        self.policy_question = None
        self.service = service
        self.selection = selection
        self.allowed = frozenset(REGISTRY if allowed is None else allowed).intersection(REGISTRY)
        self.sellers = dict(sellers or {})
        if len(self.sellers) > 20:
            raise ValueError("Select at most 20 seller aliases")
        for alias in self.sellers:
            SellerRef(seller=alias)

    def parse(self, name, arguments):
        if name not in self.allowed:
            raise PermissionError
        args = REGISTRY[name].model_validate(arguments, strict=True)
        if isinstance(args, Draft):
            if len(set(args.orders)) != len(args.orders):
                raise ValueError("Repeated order")
            args = Draft(orders=sorted(args.orders, key=lambda alias: int(alias[1:])))
        return args

    def execute(self, name: str, arguments: dict) -> Result:
        try:
            args = self.parse(name, arguments)
            return self._run(name, args)
        except PermissionError:
            return Result(status="denied")
        except (ValidationError, ValueError):
            return Result(status="invalid")
        except Missing:
            return Result(status="missing")
        except Exception:
            return Result(status="unavailable")

    def _row(self, alias):
        rank = int(alias[1:])
        if rank > self.selection.capacity:
            raise Missing("order")
        rows = self.service.queue(self.selection, Page(offset=rank-1, limit=1)).orders
        if not rows or rows[0].rank != rank:
            raise Missing("order")
        return rows[0]

    def _order(self, alias):
        return packet(self.service, self.selection, self._row(alias).order_id)

    def _policy(self, alias):
        from fulfilment.retrieval.corpus import load_sections
        from fulfilment.retrieval.rules import assess
        from fulfilment.retrieval.search import Index

        if not self.policy_question:
            raise ValueError("Policy lookup needs an investigation question")
        row = self._row(alias)
        q = self.selection
        if (row.run_id, row.cutoff, row.strategy) != (q.run_id, q.cutoff, q.strategy):
            raise ValueError("Inconsistent queue scope")
        sections = load_sections()
        hits = Index(sections).search(self.policy_question, q.cutoff.date(),
                                      corpus="demo", mode=self.policy_mode)
        decision = assess(row, hits, sections)
        source = decision.source
        label = decision.action.replace("_", " ")
        facts = [Fact(id=f"{alias}.policy", text=(
            f"{alias} — Fictional policy assessment for human review — {label}. {decision.reason}"
        ))]
        if source:
            facts.append(Fact(id=f"{alias}.{source.evidence_id}", text=(
                f"{alias} — Demo {source.policy_id} v{source.version} §{source.section} "
                f"({source.heading}). Source passage — “{source.text}”"
            )))
        return Result(facts=facts, limitations=[
            "Demo policy only. Queue routing and risk scores are unchanged. Nothing was sent."
        ])

    def _run(self, name, args):
        service, q = self.service, self.selection
        if isinstance(args, Empty):
            info = packet(service, q)
            return Result(facts=info.facts, limitations=info.limitations)
        if isinstance(args, Top):
            queue = service.queue(q, Page(limit=args.limit))
            facts = [Fact(id="queue.size", text=(
                f"Showing {len(queue.orders)} of {queue.selected} selected orders in {q.strategy} rank order."
            ))]
            for row in queue.orders:
                facts.append(Fact(id=f"queue.O{row.rank}", text=(
                    f"O{row.rank} ranks {row.rank}, with {row.remaining_hours:.6g} hours to deadline."
                )))
            return Result(facts=facts)
        if name == "search_policy":
            return self._policy(args.order)
        if isinstance(args, OrderRef):
            info = self._order(args.order)
            risk = name == "get_risk_explanation"
            facts = [Fact(id=f"{args.order}.{f.id}", text=f"{args.order} — {f.text}")
                     for f in info.facts if f.id.startswith("model.") == risk]
            return Result(status="ok" if facts else "missing", facts=facts, limitations=info.limitations)
        if isinstance(args, SellerRef):
            if args.seller not in self.sellers:
                raise Missing("seller")
            seller_id = self.sellers[args.seller]
            if isinstance(args, Period):
                facts = compare(service, q, seller_id, date.fromisoformat(args.earlier))
                partial = any(f.id == "trend.incomplete" for f in facts)
            else:
                seller = service.seller(q, seller_id)
                rate = (f"observed late share {seller.late_share:.2%}" if seller.late_share is not None
                        else f"seller rate unavailable below {seller.minimum_sample} deliveries")
                facts = [Fact(id="history", text=(
                    f"{seller.representative_orders} distinct eligible orders assigned to this representative "
                    f"seller. Across {seller.observed_deliveries} observed deliveries, {rate}."
                ))]
                partial = False
            return Result(status="missing" if partial else "ok", facts=[
                Fact(id=f"{args.seller}.{f.id}", text=f"{args.seller} — {f.text}") for f in facts])
        if isinstance(args, Capacity):
            current = service.summary(q)
            scenario = service.comparison(q.model_copy(update={"capacity": args.capacity}))
            before, after = current.selected, scenario.selected_per_strategy
            return Result(facts=[
                Fact(id="capacity.change", text=(
                    f"Changing {q.strategy} capacity from {q.capacity} to {args.capacity} slots selects "
                    f"{after} instead of {before} orders. {min(before, after)} stay, "
                    f"{max(before-after, 0)} leave and {max(after-before, 0)} enter the queue."
                )),
                Fact(id="capacity.overlap", text=(
                    f"At {args.capacity} slots the two strategies share {scenario.shared_orders} orders."
                ))], limitations=["Membership only. The effect on delivery outcomes is unknown."])
        if isinstance(args, Draft):
            facts = []
            for alias in args.orders:
                info = self._order(alias)
                facts.append(Fact(id=f"draft.{alias}", text=(
                    f"Draft for human review — {alias}. {info.facts[0].text}"
                )))
            return Result(facts=facts, draft=True, limitations=[
                "Approval required. Nothing was sent. Missing records do not establish a cause."])
        raise PermissionError
