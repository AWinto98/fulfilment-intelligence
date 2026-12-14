"""Compare full queues with a fixed budget and common label visibility."""
import numpy as np
import pandas as pd

from .rolling import summary


def rules(frame):
    dispatch = (frame.approved.eq(1) & frame.handed_off.eq(0) & frame.hours_since_approval.ge(48))
    points = (2 * dispatch + frame.age_hours.ge(72).astype(int)
              + (frame.seller_n.ge(20) & frame.seller_rate_delta.gt(0)).astype(int)
              + frame.remaining_hours.le(48).astype(int))
    return {"deadline_first": np.zeros(len(frame)), "milestone_rule": points.to_numpy()}


def blends(frame, predictions):
    # One day of urgency is worth half a point of base risk.
    hybrid = predictions["base"] - frame.remaining_hours.to_numpy() / 48
    ranks = pd.DataFrame({name: predictions[name] for name in ["base", "xgb_rank", "lambda_rank"]})
    ensemble = ranks.groupby(frame.cutoff.to_numpy()).rank(pct=True).mean(axis=1)
    return {"hybrid": hybrid, "ensemble": ensemble.to_numpy()}


def metrics(queue, labels, reference, ideal, days):
    result, _ = summary(queue, labels, reference)
    relevant = queue.order_id.map(labels).eq(1)
    discounts = 1 / np.log2(queue["rank"] + 1)
    dcg = (relevant * discounts).groupby(queue.cutoff).sum().reindex(ideal.index, fill_value=0)
    result.update(precision_100=result["late_slots"] / (100 * days),
                  recall_100=float((relevant.groupby(queue.cutoff).sum().reindex(ideal.index, fill_value=0)
                                    / ideal["late"]).mean()),
                  ndcg_100=float((dcg / ideal["dcg"]).mean()),
                  unused=days * 100 - len(queue))
    return result


def compare(frame, predictions, labels, unseen=None, policies=None):
    from .policies import replay

    view = frame[["cutoff", "order_id", "deadline"]].copy()
    view["milestone"] = np.select([frame.handed_off.eq(1), frame.approved.eq(1)],
                                   ["Carrier handoff", "Approved"], default="Purchased")
    days = frame.cutoff.nunique()
    counts = frame.order_id.map(labels).eq(1).groupby(frame.cutoff).sum()
    terms = np.r_[0, np.cumsum(1 / np.log2(np.arange(2, 102)))]
    ideal = pd.DataFrame({"late": counts, "dcg": terms[counts.clip(upper=100)]})
    ideal = ideal.loc[ideal.late.gt(0)]
    if ideal.empty:
        raise ValueError("No confirmed late candidates")
    rows, weekly, filtered = [], [], []
    for name, risk in {**rules(frame), **predictions}.items():
        queues = replay(view.assign(risk=np.asarray(risk)))
        if name == "deadline_first":
            controls = {policy: summary(q, labels, pd.Series(dtype=float))[1]
                        for policy, q in queues.items() if policies is None or policy in policies}
            reference = controls["daily"]
        for policy, q in queues.items():
            if policies is not None and policy not in policies:
                continue
            paired, _ = summary(q, labels, controls[policy])
            key = dict(strategy=name, policy=policy)
            matched = {"same_policy_" + k: paired[k] for k in
                       ["shared", "earlier", "later", "paired_median_hours"]}
            rows.append(dict(**key, **matched, **metrics(q, labels, reference, ideal, days)))
            if unseen is not None:
                subset = q.loc[q.order_id.isin(unseen)]
                values, _ = summary(subset, labels, reference.loc[reference.index.isin(unseen)])
                filtered.append(dict(**key, **values))
            # Credit a distinct catch only on the first alert in the full run.
            first = q.drop_duplicates("order_id")
            late = first.loc[first.order_id.map(labels).eq(1)]
            week = (late.cutoff - frame.cutoff.min()).dt.days // 7
            counts = week.value_counts().reindex(range((days + 6) // 7), fill_value=0)
            weekly.extend(dict(**key, week=int(w + 1), first_late=int(n)) for w, n in counts.items())
    return pd.DataFrame(rows), pd.DataFrame(weekly), pd.DataFrame(filtered)


def select(results):
    """Require at least the daily deadline median, then maximise distinct catches."""
    daily = results.loc[(results.strategy == "deadline_first") & (results.policy == "daily")].iloc[0]
    ordered = results.sort_values(["unique_late", "median_hours", "repeats", "strategy", "policy"],
                                  ascending=[False, False, True, True, True])
    choices = {}
    for category, group in [
        ("deadline", ordered.loc[ordered.strategy.eq("deadline_first")]),
        ("challenger", ordered.loc[~ordered.strategy.isin(["deadline_first", "milestone_rule"])])
    ]:
        acceptable = group.loc[group.median_hours.ge(daily.median_hours)]
        if group.empty:
            raise ValueError("Missing candidate group")
        winner = (group if acceptable.empty else acceptable).iloc[0]
        choices[category] = dict(strategy=winner.strategy, policy=winner.policy,
                                 meets_warning_floor=not acceptable.empty)
    return choices
