"""Evaluate reviewed structured rules independently of retrieval scores."""
from dataclasses import dataclass
from datetime import timedelta

from fulfilment.api.contracts import Order
from .corpus import Section


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    source: Section | None = None


def assess(order: Order, hits: tuple[Section, ...], sections: tuple[Section, ...]) -> Decision:
    day = order.cutoff.date()
    active = [s for s in sections if s.corpus == "demo" and s.active(day)]
    if not hits or any(s not in active for s in hits):
        return Decision("manual_review", "No verified policy match.")
    source = hits[0]
    if len({s.action for s in hits}) > 1 or sum(s.policy_id == source.policy_id for s in active) != 1:
        return Decision("manual_review", "Conflicting effective procedures.")
    if order.ambiguous:
        if source.action == "manual_review":
            return Decision("manual_review", "Milestone evidence is flagged as ambiguous.", source)
        return Decision("manual_review", "Ambiguous milestones prevent contact.")
    approved, handoff = order.approved_at, order.handoff_at
    if (order.seller_count != 1 or not order.seller_id or approved is None
            or not order.cutoff - timedelta(hours=order.age_hours) <= approved <= order.cutoff
            or (handoff and not approved <= handoff <= order.cutoff)
            or order.deadline - order.cutoff != timedelta(hours=order.remaining_hours)):
        return Decision("manual_review", "A single seller and a clear approval timeline are required.")
    target = "carrier_follow_up" if handoff else "seller_follow_up"
    if source.action != target:
        return Decision("manual_review", "The retrieved procedure does not fit the recorded milestones.")
    remaining = order.deadline - order.cutoff
    fits = timedelta(0) < remaining <= timedelta(hours=source.within_hours)
    reason = (f"One seller, clear milestones, approval at {approved.isoformat()}. "
              f"Time to deadline {remaining.total_seconds() / 3600:.12g} hours (limit {source.within_hours} hours). ")
    if handoff:
        reason += f"Carrier handoff recorded at {handoff.isoformat()}."
    else:
        elapsed = order.cutoff - approved
        fits = fits and elapsed > timedelta(hours=source.after_hours)
        reason += (f"No recorded handoff. Time since approval {elapsed.total_seconds() / 3600:.12g} hours "
                   f"(must exceed {source.after_hours} hours).")
    return Decision(target if fits else "manual_review",
                    reason + (" Timing met." if fits else " Timing outside policy."), source)
