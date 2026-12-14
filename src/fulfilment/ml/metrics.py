"""Daily rankings and diagnostics. Unknown outcomes still occupy slots."""
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss


def rank(frame, scores):
    if len(scores) != len(frame) or not np.isfinite(scores).all():
        raise ValueError("Missing or invalid risk scores")
    if frame.duplicated(["cutoff", "order_id"]).any():
        raise ValueError("Duplicate candidate")
    ranked = frame[["cutoff", "order_id", "deadline"]].assign(risk=scores)
    ranked = ranked.sort_values(["cutoff", "risk", "deadline", "order_id"],
                       ascending=[True, False, True, True])
    ranked["rank"] = ranked.groupby("cutoff").cumcount() + 1
    return ranked


def evaluate(frame, scores):
    ranked = rank(frame, scores)
    selected = ranked.loc[ranked["rank"] <= 100].copy()
    selected["target"] = frame.loc[selected.index, "target"]
    late = selected.loc[selected.target == 1]
    first = late.drop_duplicates("order_id")
    hours = (first.deadline - first.cutoff).dt.total_seconds() / 3600
    known = frame.target.notna().to_numpy()
    y, p = frame.target.to_numpy()[known], scores[known]
    bins = pd.DataFrame({"bin": np.minimum((p * 10).astype(int), 9), "risk": p, "late": y})
    calibration = bins.groupby("bin").agg(rows=("risk", "size"), mean_score=("risk", "mean"),
                                           late_share=("late", "mean")).reset_index()
    return dict(unique_late=len(first), median_hours=float(hours.median()) if len(first) else 0.,
                used=len(selected), late_slots=len(late), known_slots=int(selected.target.count()),
                average_precision=float(average_precision_score(y, p)),
                brier=float(brier_score_loss(y, p))), calibration, ranked
