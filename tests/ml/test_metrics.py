import numpy as np
import pandas as pd
import pytest
from fulfilment.ml.metrics import evaluate, rank


def test_caps_unknowns_repeats_and_id_ties():
    df = pd.DataFrame(dict(cutoff=pd.Timestamp("2018-01-01 09:00"),
                           deadline=pd.Timestamp("2018-01-03"),
                           order_id=[f"{i:03}" for i in reversed(range(101))],
                           target=[1, np.nan, 1] + [0]*98))
    df = pd.concat([df, df.assign(cutoff=pd.Timestamp("2018-01-02 09:00"))], ignore_index=True)
    metrics, _, ranked = evaluate(df, np.ones(len(df)) * 0.25)
    assert metrics["used"] == 200 and metrics["known_slots"] == 198
    assert metrics["late_slots"] == 2 and metrics["unique_late"] == 1
    assert metrics["median_hours"] == 39
    assert set(ranked.loc[ranked["rank"] == 101, "order_id"]) == {"100"}


def test_invalid_scores():
    with pytest.raises(ValueError):
        rank(pd.DataFrame({"order_id": ["a"]}), np.array([np.nan]))
