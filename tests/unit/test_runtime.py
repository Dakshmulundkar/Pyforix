import json
import sys
from unittest.mock import patch
from uuid import uuid4

import pytest

from pyforix.config import RecordingConfig, load_config
from pyforix.instrumentation.filters import source_path
from pyforix.instrumentation.tracer import Tracer
from pyforix.recording.recorder import Recorder
from pyforix.recording.serializer import Snapshot


def test_cycle_and_tags():
    values = []
    values.append(values)
    raw, status = Snapshot(RecordingConfig()).capture(
        {
            "v": values,
            "d": {1: "int", "1": "str"},
            "t": (True, None, float("inf")),
            "s": frozenset({1, 2}),
        }
    )
    obj = json.loads(raw)
    assert status == "complete"
    assert obj["v"]["items"] == [{"type": "ref", "object_ref": "o1"}]
    assert [pair[0]["type"] for pair in obj["d"]["items"]] == ["int", "str"]
    assert obj["t"]["items"][-1]["value"] == "inf"
    assert obj["s"]["type"] == "frozenset"


def test_limits():
    snap = Snapshot(RecordingConfig(max_object_depth=1, max_string_bytes=3, max_collection_items=2))
    assert snap.freeze([[], 1, 2])["truncated"]
    assert snap.freeze([[]])["items"][0]["reason"] == "depth_limit"
    assert snap.freeze("éé")["reason"] == "string_limit"
    assert snap.freeze(2**3000)["reason"] == "integer_limit"
    assert Snapshot(RecordingConfig(capture_locals=False)).capture({"v": 1}) == (b"{}", "disabled")


@pytest.mark.parametrize(
    "setting",
    [
        "max_events=0",
        "max_seconds=true",
        "max_object_depth=1000",
        "include_paths='*'",
        "capture_source=42",
        "queue_capacity=0",
        "checkpoint_interval=0",
    ],
)
def test_invalid_config(tmp_path, setting):
    path = tmp_path / "config.toml"
    path.write_text("[recording]\n" + setting)
    with pytest.raises(ValueError):
        load_config(path)


def test_scope(tmp_path):
    cfg = RecordingConfig(include_paths=("*.py",))
    assert source_path(str(tmp_path / "app.py"), tmp_path, cfg) == "app.py"
    for name in ["../outside.py", "site-packages/app.py", ".venv/app.py", "test.txt", ".env.py"]:
        assert source_path(str(tmp_path / name), tmp_path, cfg) is None


def test_hook_ownership_and_time_limit(tmp_path):
    folder = tmp_path / str(uuid4())
    folder.mkdir()
    sink = Recorder(folder, RecordingConfig(), "script")
    tracer = Tracer(tmp_path, sink)
    original = sys.gettrace()
    with patch.object(sys, "gettrace", return_value=object()), pytest.raises(RuntimeError):
        tracer.start()
    assert sys.gettrace() is original
    sink.start -= 3601 * 10**9
    assert not sink.active() and sink.reason == "duration_limit"
    sink.finish("completed", 0)


def test_safe_documented_sections(tmp_path, monkeypatch):
    from pyforix.storage.catalog import session_root

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYFORIX_HOME", raising=False)
    path = tmp_path / "pyforix.toml"
    path.write_text(f"""[recording]
capture_globals = true
[privacy]
redact_secrets = true
index_text_values = false
[storage]
home = "{tmp_path.as_posix()}"
[server]
host = "127.0.0.1"
port = 8080
""")
    assert load_config(path).capture_globals and session_root() == tmp_path / "sessions"
    for invalid in (
        "[privacy]\nredact_secrets=false",
        "[privacy]\nindex_text_values=true",
        "[storage]\nhome='../'",
        "[server]\nhost='0.0.0.0'",
        "[server]\nport=70000",
    ):
        path.write_text(invalid)
        with pytest.raises(ValueError):
            load_config(path)
