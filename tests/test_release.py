from contextlib import closing
import sqlite3

import pytest

from scripts import release, release_manifest


def test_version_mismatch():
    candidate = release_manifest.manifest()
    candidate["sha256"]["policy"] = "old"
    with pytest.raises(ValueError, match="policy"):
        release_manifest.check(candidate)


def test_demo_has_no_inherited_targets(monkeypatch):
    for key in ("API_SQLITE", "API_EXPLANATIONS", "HISTORY_PORT", "PGHOST",
                "FULFILMENT_LANGFUSE_URL", "OPENAI_API_KEY"):
        monkeypatch.setenv(key, "example.invalid")
    assert "example.invalid" not in release.offline_env().values()


def test_demo_is_disposable_and_preserves_other_files(tmp_path, monkeypatch):
    monkeypatch.setattr(release, "ROOT", tmp_path)
    existing = tmp_path / "demo.sqlite"
    existing.write_bytes(b"existing")
    with release.fixture("check") as (db, _):
        with closing(sqlite3.connect(db)) as conn:
            assert conn.execute("select source from runs").fetchall() == [("synthetic",)]
            assert conn.execute("select count(*) from candidates").fetchone() == (130,)
    assert not db.exists()
    assert existing.read_bytes() == b"existing"


def test_occupied_port_refused_before_server_launch(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Child process started despite port collision")

    monkeypatch.setattr(release.subprocess, "Popen", unexpected)
    with release.socket.socket() as sock:
        sock.bind((release.LOCAL, 0))
        sock.listen()
        with pytest.raises(OSError):
            with release.service("unused", sock.getsockname()[1], {}, None):
                pytest.fail("Occupied port was accepted")
