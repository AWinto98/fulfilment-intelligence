"""Compare pinned operational seller observations with an earlier morning."""
from datetime import date, datetime

from fulfilment.api.contracts import Selection, Seller
from fulfilment.api.service import Missing, Service

from .evidence import Fact


def _snapshot(label: str, seller: Seller, eligible: int) -> Fact:
    if seller.late_share is None:
        share = f"Seller late share unavailable with fewer than {seller.minimum_sample} observed deliveries."
    else:
        share = f"Observations support a seller late share of {seller.late_share:.2%}."
    return Fact(id=f"trend.{label}", text=(
        f"At {seller.cutoff.isoformat(sep=' ')}, this seller represented "
        f"{seller.representative_orders} of {eligible} distinct eligible orders and had "
        f"{seller.observed_deliveries} cumulative observed deliveries. {share}"
    ))


def compare(service: Service, selection: Selection, seller_id: str, earlier: date) -> list[Fact]:
    """Use the same run and wall-clock time for both as-of mornings."""
    if not isinstance(earlier, date) or isinstance(earlier, datetime):
        raise ValueError("The earlier comparison value must be a calendar date.")
    age = (selection.cutoff.date() - earlier).days
    if not 1 <= age <= 366:
        raise ValueError("The earlier comparison date must be 1 to 366 days before the pinned cutoff.")

    current = service.seller(selection, seller_id)
    current_fact = _snapshot("current", current, service.summary(selection).eligible)
    prior_selection = selection.model_copy(update={"cutoff": datetime.combine(earlier, selection.cutoff.time())})
    limitations = Fact(id="trend.limitations", text=(
        "An eligible order has an open promise and no customer receipt by cutoff. "
        "Each order has at most one representative seller per morning. "
        "The seller rate uses linked orders with valid receipts by cutoff as its denominator. "
        "A receipt at or after the exclusive promised deadline counts as late. "
        "The cumulative windows overlap and exclude deliveries still unobserved at each cutoff. "
        "Changes describe recorded evidence and leave causes and eventual outcomes unknown."
    ))
    try:
        previous = service.seller(prior_selection, seller_id)
    except Missing as error:
        if error.args == ("morning",):
            reason = f"The earlier morning on {earlier.isoformat()} is unavailable in this run."
        elif error.args == ("seller",):
            reason = (f"The earlier morning on {earlier.isoformat()} has no eligible orders represented "
                      "by this seller, so its earlier delivery history is unavailable.")
        else:
            raise
        return [current_fact, Fact(id="trend.incomplete", text=reason), limitations]

    earlier_fact = _snapshot("earlier", previous, service.summary(prior_selection).eligible)
    workload_change = current.representative_orders - previous.representative_orders
    workload = Fact(id="trend.workload", text=(
        f"Change in distinct eligible orders represented by this seller per morning was {workload_change:+d}."
    ))
    if current.late_share is None or previous.late_share is None:
        change = Fact(id="trend.incomplete", text=(
            "A seller late share comparison requires both cutoffs to meet the minimum observed delivery sample."
        ))
    else:
        percentage_points = (current.late_share - previous.late_share) * 100
        change = Fact(id="trend.late_share", text=(
            f"Change in cumulative observed seller late share was {percentage_points:+.2f} percentage points."
        ))
    return [earlier_fact, current_fact, workload, change, limitations]
