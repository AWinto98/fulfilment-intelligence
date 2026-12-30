import json
import sys
from types import SimpleNamespace

import pytest

from fulfilment.ml.train import record, restore


def test_reject_untrusted_schema_before_loading(tmp_path):
    (tmp_path / "freeze.json").write_text(json.dumps({"schema": ["future_label"]}))
    with pytest.raises(ValueError, match="mismatch"):
        restore(tmp_path, {})


def test_tracking_unavailable_and_disabled(monkeypatch, tmp_path):
    def unavailable(tracking_uri):
        raise RuntimeError("tracker unavailable")
    monkeypatch.setitem(sys.modules, "mlflow", SimpleNamespace(MlflowClient=unavailable))
    assert record("test", {}, {}, False) is None
    with pytest.warns(UserWarning, match="unavailable"):
        assert record("test", {}, {}, True, database=tmp_path / "tracking.db") is None
