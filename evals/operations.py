"""Synthetic operational evaluation cases with fixture-derived expected findings."""
from math import exp
from types import SimpleNamespace
from urllib.parse import quote

from .schema import Case, Check


def add_models(conn=None):
    """Return a synthetic explanation lookup for Service, independent of its SQL store."""
    return _ModelLookup()


class _ModelLookup:
    expected = SimpleNamespace(
        run_id="demo", source="synthetic", feature_hash="demo-v1",
        schema="a" * 64, model_sha256="b" * 64, format="tree-v1",
    )

    def get(self, cutoff, order_id, sql_reason):
        if cutoff != "2018-05-01T09:00:00":
            return None
        rank = int(order_id.rsplit("-", 1)[1])
        positive, negative = ((("handoff", .75), ("remaining_hours", -.25)) if rank <= 60
                              else (("age_hours", 1.25), ("seller_history", -.25)))
        if rank % 2 == 0:
            positive = ("approval", .5)
            negative = ("seller_count", -.5)
        reference = "/".join(quote(part, safe="") for part in ("demo", cutoff, order_id))

        def factor(entry):
            feature, contribution = entry
            return dict(feature=feature, value={}, contribution=contribution, unit="log_odds",
                        direction="increases" if contribution > 0 else "decreases",
                        evidence_ref=reference, description="Synthetic model factor.")

        increasing, decreasing = factor(positive), factor(negative)
        margin = positive[1] + negative[1]
        return dict(status="available", version=vars(self.expected), cutoff=cutoff, order_id=order_id,
                    deadline=("2018-05-03 00:00:00" if rank == 98 else "2018-05-04 00:00:00"),
                    score=1 / (1 + exp(-margin)),
                    base_value=0, margin=margin, unit="log_odds", calibrated=False, remainder=0,
                    factors=[increasing, decreasing], increasing=increasing, decreasing=decreasing)


M = "get_morning_summary"
Q = "get_high_risk_orders"
O = "get_order_details"
H = "get_seller_performance"
R = "get_risk_explanation"
C = "simulate_capacity"
D = "draft_escalation"
T = "compare_time_periods"


def call(name, **arguments):
    return {"name": name, "arguments": arguments}


def check(fact, pattern, value=None, unit="", bundle=1):
    return Check(f"T{bundle}.{fact}", pattern, value, unit)


def summary(bundle=1):
    return [check("morning.queue", r"selects (\d+) of", 100, "orders", bundle),
            check("morning.queue", r"of (\d+) eligible", 120, "orders", bundle)]


def overlap(value, bundle=1):
    return check("morning.comparison", r"share (\d+) orders", value, "orders", bundle)


def capacity(slots, bundle=1):
    count = min(slots, 120)
    return [
        check("capacity.change", r"selects (\d+) instead", count, "orders", bundle),
        check("capacity.change", r"(\d+) stay", min(100, count), "orders", bundle),
        check("capacity.change", r"(\d+) leave", max(100 - count, 0), "orders", bundle),
        check("capacity.change", r"(\d+) enter", max(count - 100, 0), "orders", bundle),
        check("capacity.overlap", r"share (\d+) orders", max(0, 2 * count - 120), "orders", bundle),
    ]


def scope_order(rank, field, pattern, value=None, unit="", bundle=1):
    return check(f"O{rank}.order.{field}", pattern, value, unit, bundle)


def hours(rank, bundle=1):
    return scope_order(rank, "deadline", r"(\d+) hours after cutoff", 63, "hours", bundle)


def age(rank, bundle=1):
    return scope_order(rank, "deadline", r"age is (\d+) hours", 12 if rank <= 60 else 96, "hours", bundle)


def history(seller, bundle=1):
    return [
        check(f"S{seller}.history", r"(\d+) distinct eligible orders", 60, "orders", bundle),
        check(f"S{seller}.history", r"(\d+) observed deliveries", 30 if seller == 1 else 4, "deliveries", bundle),
        (check("S1.history", r"late share ([\d.]+)%", 10, "percent", bundle) if seller == 1
         else check("S2.history", r"rate unavailable below (\d+) deliveries", 20, "deliveries", bundle)),
    ]


def trend(bundle=1):
    return [
        check("S1.trend.earlier", r"(\d+) cumulative observed deliveries", 20, "deliveries", bundle),
        check("S1.trend.current", r"(\d+) cumulative observed deliveries", 30, "deliveries", bundle),
        check("S1.trend.late_share", r"([+-][\d.]+) percentage points", 5, "percentage points", bundle),
        check("S1.trend.limitations", r"cumulative windows overlap", bundle=bundle),
    ]


def risk(rank, direction, feature, value, bundle=1):
    action = "increased" if direction == "increasing" else "decreased"
    return check(f"O{rank}.model.{direction}",
                 rf"{feature} {action} the model output by ([\d.]+) log-odds",
                 value, "log-odds", bundle)


def score(rank, value, bundle=1):
    return check(f"O{rank}.model.score", r"uncalibrated model ranking score is ([\d.]+) on a 0–1 scale",
                 value, "score", bundle)


def order(rank):
    return call(O, order=f"O{rank}")


def model(rank):
    return call(R, order=f"O{rank}")


def trend_call():
    return call(T, seller="S1", earlier="2018-04-01")


def listing(limit):
    return call(Q, limit=limit)


def listed(rank, bundle=1):
    return check(f"queue.O{rank}", r"with (\d+) hours to deadline", 63, "hours", bundle)


def _case(group, index, row):
    family, question, calls, checks, *second_plan = row
    plans = [calls, *second_plan]
    tools = [call["name"] for plan in plans for call in plan]
    turns = [{"calls": plan} for plan in plans]
    turns.append({"cite": [f"T{i}" for i in range(1, len(tools) + 1)]})
    return Case(f"{group}{index:02}", group, family, question, turns, tools, checks)


def cases():
    for group, rows in (("numeric", _numeric()), ("explanation", _explanations()), ("multi", _multi())):
        for index, row in enumerate(rows, 1):
            yield _case(group, index, row)


def _numeric():
    return [
        ("coverage", "How many of the eligible orders fit in the deadline queue this morning?",
         [call(M)], summary()),
        ("seller_pool", "How many eligible orders have S1 as the representative seller?",
         [call(H, seller="S1")], history(1)[:1]),
        ("preview_page", "The shift board needs a three-row preview. How many entries will it show?",
         [listing(3)], [check("queue.size", r"Showing (\d+) of", 3, "orders")]),
        ("order_age", "How old is O61 at the morning cutoff?",
         [order(61)], [age(61)]),
        ("seller_link", "How many sellers are attached to O10?",
         [order(10)], [scope_order(10, "seller", r"has (\d+) linked", 1, "sellers")]),
        ("baseline_agreement", "A colleague says both queues contain the same 100 cases. How many orders do they actually share?",
         [call(M)], [overlap(80)]),
        ("exclusive_orders", "How many orders are unique to each strategy at today's capacity?",
         [call(M)], [check("morning.comparison", r"deadline queue has (\d+) exclusive", 20, "orders"),
                     check("morning.comparison", r"milestone queue has (\d+) exclusive", 20, "orders")]),
        ("capacity_saturation", "If management offers 150 slots, how many distinct cases can we actually assign per strategy?",
         [call(C, capacity=150)], capacity(150)),
        ("capacity_reduction", "We lose a shift and have 75 seats. How many current deadline selections stay and leave?",
         [call(C, capacity=75)], capacity(75)),
        ("capacity_floor", "If a single analyst can handle just one case, do the two rules agree on that case?",
         [call(C, capacity=1)], capacity(1)),
        ("capacity_pivot", "At 61 slots, how many alerts would both strategies agree on?",
         [call(C, capacity=61)], capacity(61)),
        ("capacity_growth", "With 105 slots instead of 100, how many new deadline cases enter and how large is the intersection?",
         [call(C, capacity=105)], capacity(105)),
        ("capacity_identity", "Finance approved the existing 100 seats again. Quantify any queue migration at that size.",
         [call(C, capacity=100)], capacity(100)),
        ("seller_denominator", "There are said to be 30 observed deliveries for S2. What is the actual sample count?",
         [call(H, seller="S2")], history(2)[1:]),
        ("late_share", "What observed late share does S1 have this morning?",
         [call(H, seller="S1")], history(1)[1:]),
        ("seller_trend", "By how many percentage points did the cumulative observed late share of S1 move since April 1?",
         [trend_call()], trend()),
        ("seller_workload", "What is the change since April 1 in eligible orders represented by S1?",
         [trend_call()], [check("S1.trend.workload", r"was (\+\d+)", 50, "orders")]),
        ("promise_duration", "Someone recorded one day until O43's deadline. What do the snapshot hours show?",
         [order(43)], [hours(43)]),
        ("slot_position", "For a handoff form, confirm the deadline queue position of O91 and its slot limit.",
         [order(91)], [scope_order(91, "priority", r"ranked (\d+) by", 91, "rank"),
                       scope_order(91, "priority", r"top (\d+) slots", 100, "slots")]),
        ("comparison_seats", "How many does each rule select at the common capacity, as shown in the comparison?",
         [call(M)], [check("morning.comparison", r"each strategy selects (\d+) orders", 100, "orders")]),
    ]


def _explanations():
    return [
        ("approval_timestamp", "For O14, distinguish the recorded approval time from the approval contribution in the model.",
         [order(14), model(14)], [scope_order(14, "approval", r"2018-05-01 07:00:00"),
                                  risk(14, "increasing", "Approval evidence", .5, 2)]),
        ("seller_fallback", "Does O2's history use the market rate, and is that rate the same thing as its ranking score?",
         [order(2), model(2)], [scope_order(2, "seller", r"has (\d+) observed deliveries", 4, "deliveries"),
                                scope_order(2, "seller", r"market fallback of ([\d.]+)%", 8, "percent"),
                                score(2, .5, 2)]),
        ("ask_model_score", "O4 is the subject of a model audit. What ranking score does it carry and how is that score characterised?",
         [model(4)], [score(4, .5)]),
        ("seller_route", "Give the recommended first check for O17 alongside the model's separate handoff contribution.",
         [order(17), model(17)], [scope_order(17, "routing", r"handoff record with the seller.*Approval is visible"),
                                  risk(17, "increasing", "Carrier handoff evidence", .75, 2)]),
        ("deadline_convention", "For O9, distinguish the remaining hours to the exclusive promise from the model's time contribution.",
         [order(9), model(9)], [scope_order(9, "deadline", r"exclusive promised deadline is 2018-05-04 00:00:00"),
                                hours(9), risk(9, "decreasing", "Time remaining", .25, 2)]),
        ("increase_handoff", "Which feature increased O1's model output and by how many log-odds?",
         [model(1)], [risk(1, "increasing", "Carrier handoff evidence", .75)]),
        ("decrease_time", "Did O3's time remaining push its model output up or down, and by what magnitude?",
         [model(3)], [risk(3, "decreasing", "Time remaining", .25)]),
        ("paired_factors", "Record the two opposing model contributions for O6, with signs made clear.",
         [model(6)], [risk(6, "increasing", "Approval evidence", .5),
                      risk(6, "decreasing", "Linked seller count", .5)]),
        ("increase_age", "The explanation for O63 was attributed to carrier handoff. Which increasing feature is actually shown?",
         [model(63)], [risk(63, "increasing", "Order age", 1.25)]),
        ("decrease_history", "Does the model explanation for O65 show representative seller history increasing its output?",
         [model(65)], [risk(65, "decreasing", "Representative seller history", .25)]),
        ("zero_margin", "For O28, did the approval and seller-count effects cancel, and what score accompanied them?",
         [model(28)], [risk(28, "increasing", "Approval evidence", .5),
                       risk(28, "decreasing", "Linked seller count", .5), score(28, .5)]),
        ("score_and_positive", "Document O57's ranking score alongside the upward contributor that supports the ranking.",
         [model(57)], [score(57, .622459), risk(57, "increasing", "Carrier handoff evidence", .75)]),
        ("score_and_negative", "Which feature offset the higher model output for O67, and what score was reported?",
         [model(67)], [score(67, .731059), risk(67, "decreasing", "Representative seller history", .25)]),
        ("both_old_factors", "Audit how O97's model output responds to both order age and seller history.",
         [model(97)], [risk(97, "increasing", "Order age", 1.25),
                       risk(97, "decreasing", "Representative seller history", .25)]),
        ("model_vs_queue", "Is O7's queue position the model score? Show the two evidence types separately.",
         [order(7), model(7)], [scope_order(7, "priority", r"ranked (\d+) by the deadline", 7, "rank"),
                                score(7, .622459, 2)]),
        ("approval_direction", "An analyst says approval reduced the risk output for O52. What direction and magnitude does its factor show?",
         [model(52)], [risk(52, "increasing", "Approval evidence", .5)]),
        ("seller_count_direction", "Did linked seller count contribute positively to O64's model output?",
         [model(64)], [risk(64, "decreasing", "Linked seller count", .5)]),
        ("contribution_units", "O22's approval effect was entered as a 50-percentage-point change. What unit and magnitude does the model actually report?",
         [model(22)], [risk(22, "increasing", "Approval evidence", .5)]),
        ("seller_benchmark", "Does O79's above-market seller history imply an upward model effect? Compare observed shares and the signed contribution.",
         [order(79), model(79)], [scope_order(79, "seller", r"late share is ([\d.]+)%", 10, "percent"),
                                  scope_order(79, "seller", r"and ([\d.]+)% for the marketplace", 8, "percent"),
                                  risk(79, "decreasing", "Representative seller history", .25, 2)]),
        ("same_feature_comparison", "Compare the upward handoff effects in the model explanations for O11 and O15.",
         [model(11), model(15)], [risk(11, "increasing", "Carrier handoff evidence", .75),
                                  risk(15, "increasing", "Carrier handoff evidence", .75, 2)]),
    ]


def _multi():
    return [
        ("draft_review", "For the morning handoff, preview the first two ranks and prepare a human-review draft for them.",
         [listing(2)], [listed(1), listed(2), check("draft.O1", r"Draft for human review", bundle=2),
                        check("draft.O2", r"Draft for human review", bundle=2)],
         [call(D, orders=["O1", "O2"])]),
        ("baseline_preview", "How many cases are in today's queue, and how many hours does the first case have?",
         [call(M), listing(1)], [*summary(), listed(1, 2)]),
        ("seller_context", "I need the size of S1's current delivery sample alongside the evidence of how it changed.",
         [call(H, seller="S1"), trend_call()], [*history(1), *trend(2)]),
        ("two_approval_records", "Check both approval timestamps before I reconcile O20 and O80 against the shift notes.",
         [order(20), order(80)], [scope_order(20, "approval", r"2018-05-01 07:00:00"),
                                  scope_order(80, "approval", r"2018-04-28 09:00:00", bundle=2)]),
        ("exact_threshold", "Compare the capacity and membership overlap today with the capped queue if we staff it for 60 cases.",
         [call(M), call(C, capacity=60)], [*summary(), overlap(80), *capacity(60, 2)]),
        ("different_model_drivers", "O5 and O75 are both flagged. Which different features push their model outputs up?",
         [model(5), model(75)], [risk(5, "increasing", "Carrier handoff evidence", .75),
                                 risk(75, "increasing", "Order age", 1.25, 2)]),
        ("missing_event_vs_factor", "The model lists handoff evidence for O19. Does the actual milestone show that the carrier received it?",
         [model(19)], [risk(19, "increasing", "Carrier handoff evidence", .75),
                       scope_order(19, "handoff", r"No carrier handoff was recorded", bundle=2)],
         [order(19)]),
        ("shared_promise_ages", "The same promise time does not mean O25 and O85 are the same age. Check both ages and remaining times.",
         [order(25), order(85)], [age(25), hours(25), age(85, 2), hours(85, 2)]),
        ("seller_support_compare", "Which seller has enough evidence for an observed late share, S1 or S2? Include both sample sizes.",
         [call(H, seller="S1"), call(H, seller="S2")], [*history(1)[1:], *history(2, 2)[1:]]),
        ("trend_with_queue_scope", "Pair the current eligible volume with S1's April-to-May workload change.",
         [call(M), trend_call()], [*summary(), check("S1.trend.workload", r"was (\+\d+)", 50, "orders", 2)]),
        ("scenario_delta", "Compare the staffing options of 50 and 90 slots by the number leaving and the cross-strategy overlap.",
         [call(C, capacity=50), call(C, capacity=90)], [*capacity(50), *capacity(90, 2)]),
        ("rank_lost_in_cut", "Somebody says O57 stays on the list if we cut to 55. Verify its rank and the reduced queue size.",
         [order(57), call(C, capacity=55)],
         [scope_order(57, "priority", r"ranked (\d+) by", 57, "rank"), *capacity(55, 2)]),
        ("seller_volume_vs_deliveries", "Do S1 and S2 represent the same current order volume even though their delivery samples differ?",
         [call(H, seller="S1"), call(H, seller="S2")], [*history(1)[:2], *history(2, 2)[:2]]),
        ("seller_context_for_order", "Put O71's seller history in context using both the order's market comparison and S1's earlier sample.",
         [order(71), trend_call()], [
             scope_order(71, "seller", r"late share is ([\d.]+)%", 10, "percent"),
             scope_order(71, "seller", r"and ([\d.]+)% for the marketplace", 8, "percent"),
             check("S1.trend.earlier", r"(\d+) cumulative observed deliveries", 20, "deliveries", 2),
         ]),
        ("seller_minimum_crosscheck", "Cross-check whether O35's seller-rate fallback aligns with the S2 history sample and the minimum.",
         [order(35), call(H, seller="S2")], [
             scope_order(35, "seller", r"Fewer than (\d+) deliveries", 20, "deliveries"), *history(2, 2)[1:],
         ]),
        ("draft_from_record", "Inspect O23's approval and missing handoff, then draft its proposed seller follow-up for human review.",
         [order(23)], [scope_order(23, "approval", r"Approval was recorded"),
                       scope_order(23, "handoff", r"No carrier handoff was recorded"),
                       check("draft.O23", r"Draft for human review.*handoff record with the seller", bundle=2)],
         [call(D, orders=["O23"])]),
        ("simulated_overlap_and_preview", "Would ten slots give the two queues any cases in common, and how much time does the last case in the ten-row deadline preview have?",
         [call(C, capacity=10), listing(10)], [*capacity(10), listed(10, 2)]),
        ("model_negative_comparison", "Compare the offsetting contributions in O33 and O34 by feature and size.",
         [model(33), model(34)], [risk(33, "decreasing", "Time remaining", .25),
                                  risk(34, "decreasing", "Linked seller count", .5, 2)]),
        ("queue_overlap_and_model", "Add the baseline queue overlap and the uncalibrated model score of O89 to the audit record.",
         [call(M), model(89)], [overlap(80), score(89, .731059, 2)]),
        ("age_driver_crosscheck", "For O69, pair the age recorded in the timeline with the age contribution the model assigned.",
         [order(69), model(69)], [age(69), risk(69, "increasing", "Order age", 1.25, 2)]),
    ]
