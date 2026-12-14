from dataclasses import replace
import json
import sqlite3

import joblib
import numpy as np
import pandas as pd
import pytest

from fulfilment.ml import explain as ex
from fulfilment.ml.data import FEATURES, read_features
from fulfilment.ml.metrics import rank
from fulfilment.ml.models import build


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(ex, "TEST_STOP", ex.TEST_START + pd.Timedelta(days=1))
    run, model_dir, output = (tmp_path / p for p in ("synthetic-run", "model", "out"))
    run.mkdir()
    model_dir.mkdir()
    n = 103
    cutoff = ex.TEST_START + pd.Timedelta(hours=9)
    raw = pd.DataFrame({
        "order_id": [f"{i:04}" for i in range(n)], "cutoff": cutoff,
        "deadline": cutoff.normalize() + pd.Timedelta(days=1), "remaining_hours": 15,
        "age_hours": np.arange(n) + 1, "approved_at": "", "handoff_at": "",
        "ambiguous": "f", "seller_count": 1, "seller_rate": .12, "market_rate": .12, "seller_n": 0,
    })
    raw.to_csv(run / "features.csv", index=False)
    (run / "manifest.csv").write_text("fingerprint\nsynthetic\n")
    frame = read_features(run / "features.csv")
    x = frame[FEATURES]
    model = build("xgboost", {"n_estimators": 4, "max_depth": 2}, 1729, 1)
    model.fit(x, x.age_hours.gt(40).astype(int))
    joblib.dump(model, model_dir / "candidate.joblib")
    risk = model.predict_proba(x)[:, 1]
    ranked = rank(frame, risk)
    ranked.to_csv(model_dir / "scores.csv", index=False)
    ranked.iloc[:100].assign(action="Check delivery").to_csv(model_dir / "model_queue.csv", index=False)
    x.assign(risk=risk).head(12).to_csv(model_dir / "fixture.csv", index=False)
    frozen = dict(mode="train", schema=FEATURES, predictors=",".join(FEATURES),
                  simulation=run.name, source="synthetic", selected={"settings": {"family": "xgboost"}},
                  feature_hash=ex.digest(run / "features.csv"), model_sha256=ex.digest(model_dir / "candidate.joblib"),
                  lock=ex.digest(ex.Path("uv.lock")), train_end="2018-01-01", validation_end=str(ex.TEST_START), test_end=str(ex.TEST_STOP))
    (model_dir / "freeze.json").write_text(json.dumps(frozen))
    return run, model_dir, output, cutoff.isoformat(), ranked.order_id.tolist()


def test_cached_and_on_demand(fixture):
    run, model, output, cutoff, ids = fixture
    expected = ex.version(model)
    ex.build_cache(run, model, output)
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["queued"] == 100 and manifest["snapshots"] == 103
    assert manifest["max_margin_error"] < ex.MARGIN_ATOL
    assert len(manifest["importance"]) == 7
    with sqlite3.connect(output / ex.CACHE) as db:
        assert db.execute("SELECT count(explanation) FROM snapshots").fetchone() == (100,)
    service = ex.Lookup(output, model, expected)
    for order in (ids[0], ids[100]):
        item = service.get(cutoff, order, "SQL action")
        assert item["status"] == "available" and len(item["factors"]) == 7
        assert item["order_id"] == order and item["cutoff"] == cutoff
        assert item["score"] == pytest.approx(1 / (1 + np.exp(-item["margin"])), abs=ex.SCORE_ATOL)
        assert item["version"]["model_sha256"] == expected.model_sha256
        assert item == service.get(cutoff, order, "SQL action")
    assert service.get("2018-04-03T09:00:00", ids[0], "Use queue") == ex.unavailable("Use queue")
    assert service.get(cutoff, "unknown", "Use queue") == ex.unavailable("Use queue")
    with pytest.raises(FileExistsError):
        ex.build_cache(run, model, output)


@pytest.mark.parametrize("change", ["run_id", "model_sha256", "feature_hash", "schema", "format"])
def test_stale_request(fixture, change):
    run, model, output, cutoff, ids = fixture
    ex.build_cache(run, model, output)
    expected = replace(ex.version(model), **{change: "changed"})
    result = ex.Lookup(output, model, expected).get(cutoff, ids[0], "Follow up with carrier")
    assert result == ex.unavailable("Follow up with carrier") and "carrier" in result["text"]


@pytest.mark.parametrize("file", ["candidate.joblib", "fixture.csv", "scores.csv", "model_queue.csv",
                                  "freeze.json", ex.CACHE])
def test_missing_or_changed_artifact(fixture, file):
    run, model, output, cutoff, ids = fixture
    ex.build_cache(run, model, output)
    expected = ex.version(model)
    path = (output if file == ex.CACHE else model) / file
    active = ex.Lookup(output, model, expected)
    if file == "candidate.joblib":
        path.unlink()
    else:
        path.write_text("changed")
    assert active.get(cutoff, ids[0], "SQL reason") == ex.unavailable("SQL reason")
    assert ex.Lookup(output, model, expected).get(cutoff, ids[0], "SQL reason") == ex.unavailable("SQL reason")


def test_refuse_wrong_rank_and_oversize(fixture):
    run, model, output, _, _ = fixture
    q = pd.read_csv(model / "model_queue.csv", dtype={"order_id": str})
    q.loc[0, "rank"] = 2
    q.to_csv(model / "model_queue.csv", index=False)
    with pytest.raises(ValueError, match="ranking changed"):
        ex.build_cache(run, model, output)
    assert not output.exists()
    with pytest.raises(ValueError, match="100"):
        ex.explain_batch(None, pd.DataFrame(index=range(101)), ex.version(model))


def test_empty_fixture_rejected(fixture):
    run, model, output, _, _ = fixture
    pd.read_csv(model / "fixture.csv").iloc[:0].to_csv(model / "fixture.csv", index=False)
    with pytest.raises(ValueError, match="fixture"):
        ex.build_cache(run, model, output)


@pytest.mark.parametrize(("field", "value"), [("train_end", "2017-09-01"), ("schema", FEATURES[::-1]),
                                                ("selected", {"settings": {"family": "forest"}})])
def test_incompatible_version_rejected(fixture, field, value):
    _, model, _, _, _ = fixture
    path = model / "freeze.json"
    frozen = json.loads(path.read_text())
    frozen[field] = value
    path.write_text(json.dumps(frozen))
    with pytest.raises(ValueError, match="Unsupported"):
        ex.version(model)
