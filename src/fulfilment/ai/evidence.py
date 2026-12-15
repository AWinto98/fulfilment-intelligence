"""Locally rendered, allowlisted evidence for grounded operational briefings."""
from typing import Literal

from pydantic import Field, NaiveDatetime, ValidationError

from fulfilment.api.contracts import Contract, Factor, Order, Selection, Strategy
from fulfilment.api.service import Service
from fulfilment.api.routing import route_action

OrderAction = Literal["manual_review", "seller_follow_up", "carrier_follow_up"]
Action = OrderAction | Literal["review_queue"]


class Fact(Contract):
    id: str
    text: str


class ModelStamp(Contract):
    format: Literal["tree-v1"]
    model_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    schema_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class Packet(Contract):
    evidence_version: Literal["operational-v1"] = "operational-v1"
    kind: Literal["morning", "order"]
    cutoff: NaiveDatetime
    strategy: Strategy
    facts: list[Fact] = Field(min_length=1, max_length=10)
    action: Action
    limitations: list[str]
    model_version: ModelStamp | None = None


_ROUTING: dict[str, tuple[OrderAction, str]] = {
    "Uncertain milestone evidence; manual review": (
        "manual_review", "Review manually because the recorded milestones are ambiguous.",
    ),
    "Missing seller association; manual review": (
        "manual_review", "Review manually because the snapshot has no linked seller.",
    ),
    "Multiple sellers with order-level milestones; manual review": (
        "manual_review", "Review manually because milestones are recorded at order level and multiple sellers are linked.",
    ),
    "No approval recorded by cutoff; manual review": (
        "manual_review", "Review manually because approval is missing from the snapshot.",
    ),
    "Recorded carrier handoff; carrier follow-up": (
        "carrier_follow_up", "Follow up with the carrier because the handoff is recorded.",
    ),
    "Approved with no recorded carrier handoff; seller follow-up": (
        "seller_follow_up", "Check the handoff record with the seller. Approval is visible and the handoff is unrecorded.",
    ),
}
# Phase 06's existing synthetic store uses a separate, fixed routing phrase.
_ROUTING["Check the missing handoff with the seller."] = _ROUTING[
    "Approved with no recorded carrier handoff; seller follow-up"
]

_FACTOR_NAMES = {
    "age_hours": "Order age",
    "remaining_hours": "Time remaining",
    "approval": "Approval evidence",
    "handoff": "Carrier handoff evidence",
    "seller_history": "Representative seller history",
    "seller_count": "Linked seller count",
    "ambiguous": "Milestone ambiguity",
}
_CAUSE_UNKNOWN = "The available evidence cannot determine the cause of a potential delay."


def _morning(service: Service, selection: Selection) -> Packet:
    summary = service.summary(selection)
    comparison = service.comparison(selection)
    if summary.eligible == 0:
        queue = f"No orders were eligible for the {summary.strategy} queue at this cutoff."
    else:
        queue = (f"Review the {summary.strategy} queue. It selects {summary.selected} of "
                 f"{summary.eligible} eligible orders.")
    queue += f" Requested capacity is {summary.capacity} slots."
    if summary.scenario:
        queue += f" The original run used {summary.baseline_capacity} slots."
    return Packet(
        kind="morning", cutoff=selection.cutoff, strategy=selection.strategy, action="review_queue",
        facts=[
            Fact(id="morning.queue", text=queue),
            Fact(id="morning.comparison", text=(
                f"At {comparison.capacity} slots, each strategy selects {comparison.selected_per_strategy} orders. "
                f"They share {comparison.shared_orders} orders. The deadline queue has {comparison.deadline_only} "
                f"exclusive orders and the milestone queue has {comparison.milestone_only} exclusive orders."
            )),
        ],
        limitations=[
            "The cutoff uses dataset wall time. The comparison measures queue membership only.",
            "Delivery outcomes are unknown at this cutoff.",
            _CAUSE_UNKNOWN,
        ],
    )


def _seller_fact(service: Service, selection: Selection, order: Order) -> Fact:
    noun = "seller" if order.seller_count == 1 else "sellers"
    text = f"The order has {order.seller_count} linked {noun}."
    if order.seller_id is None:
        return Fact(id="order.seller", text=text + " Representative seller history is unavailable.")
    seller = service.seller(selection, order.seller_id)
    text += f" The representative seller has {seller.observed_deliveries} observed deliveries."
    if seller.late_share is None:
        text += (f" Fewer than {seller.minimum_sample} deliveries support only the market fallback "
                 f"of {seller.market_share_late:.2%}.")
    else:
        text += (f" The historical late share is {seller.late_share:.2%} for the representative seller "
                 f"and {seller.market_share_late:.2%} for the marketplace.")
    return Fact(id="order.seller", text=text)


def _model_fact(factor: Factor | None, direction: Literal["increasing", "decreasing"]) -> Fact | None:
    if factor is None or factor.feature not in _FACTOR_NAMES:
        return None
    if direction == "increasing" and factor.contribution > 0:
        change = "increased"
    elif direction == "decreasing" and factor.contribution < 0:
        change = "decreased"
    else:
        return None
    return Fact(id=f"model.{direction}", text=(
        f"{_FACTOR_NAMES[factor.feature]} {change} the model output by "
        f"{abs(factor.contribution):.6g} log-odds."
    ))


def _order(service: Service, selection: Selection, order_id: str) -> Packet:
    order = service.order(selection, order_id)
    try:
        action, routing = _ROUTING[order.action]
    except KeyError:
        raise RuntimeError("Unknown operational routing action") from None
    expected = route_action(order.ambiguous, order.seller_count, order.approved_at, order.handoff_at)
    if (action, routing) != _ROUTING[expected]:
        raise RuntimeError("Inconsistent operational routing action")
    membership = "within" if order.rank <= selection.capacity else "outside"
    priority = (f"The order is ranked {order.rank} by the {order.strategy} strategy, "
                f"{membership} the requested top {selection.capacity} slots.")
    if order.score_unit == "points":
        priority += f" Its SQL milestone score is {order.score} points."
    deadline = (f"The exclusive promised deadline is {order.deadline.isoformat(sep=' ')}, "
                f"{order.remaining_hours:.6g} hours after cutoff. Order age is {order.age_hours:.6g} hours.")
    approval = (f"Approval was recorded at {order.approved_at.isoformat(sep=' ')}."
                if order.approved_at is not None else "No approval was recorded by the cutoff.")
    handoff = (f"Carrier handoff was recorded at {order.handoff_at.isoformat(sep=' ')}."
               if order.handoff_at is not None else "No carrier handoff was recorded by the cutoff.")
    facts = [
        Fact(id="order.routing", text=routing),
        Fact(id="order.priority", text=priority),
        Fact(id="order.deadline", text=deadline),
        Fact(id="order.approval", text=approval),
        Fact(id="order.handoff", text=handoff),
        _seller_fact(service, selection, order),
    ]
    limitations = ["Times use dataset wall time.", _CAUSE_UNKNOWN]
    if order.approved_at is None or order.handoff_at is None:
        limitations.append("Missing records leave the underlying events uncertain.")

    explanation = service.explanation(selection, order_id)
    version = None
    if explanation.status == "available":
        try:
            version = ModelStamp(format=explanation.version.format,
                                 model_sha256=explanation.version.model_sha256,
                                 schema_digest=explanation.version.schema_digest)
        except ValidationError:
            pass
        if version is not None:
            facts.append(Fact(id="model.score",
                              text=f"The uncalibrated model ranking score is {explanation.score:.6g} on a 0–1 scale."))
            for direction, factor in (("increasing", explanation.increasing), ("decreasing", explanation.decreasing)):
                fact = _model_fact(factor, direction)
                if fact is not None:
                    facts.append(fact)
            limitations.append("The model score cannot estimate the probability of a late delivery.")
    if version is None:
        limitations.append("A model explanation is unavailable for this snapshot. The recommendation uses SQL evidence.")
    return Packet(kind="order", cutoff=selection.cutoff, strategy=selection.strategy,
                  action=action, facts=facts, limitations=limitations, model_version=version)


def packet(service: Service, selection: Selection, order_id: str | None = None) -> Packet:
    """Select one known operational snapshot and project only provider-safe facts."""
    if order_id is None:
        return _morning(service, selection)
    return _order(service, selection, order_id)
