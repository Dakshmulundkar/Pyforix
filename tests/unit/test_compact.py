import json
from dataclasses import asdict

import pytest

from pyforix.models import Event
from pyforix.recording.deltas import apply
from pyforix.recording.recorder import fits
from pyforix.recording.serializer import encode
from pyforix.storage.repository import StateUnavailable, decode


def test_delta_versions():
    state = {}
    full = {
        "frame": "f1",
        "retire": None,
        "enter": True,
        "meta": {"line": 1, "function": "buy"},
        "set": {"x": 2},
        "remove": [],
    }
    patch = {
        "frame": "f1",
        "retire": None,
        "enter": False,
        "patch": {"line": 2},
        "set": {"y": 4},
        "remove": ["x"],
    }
    for version, delta in enumerate((full, patch), 1):
        row = {"codec": "json", "model_version": version, "payload": json.dumps(delta)}
        apply(state, decode(row, delta=True))
        with pytest.raises(StateUnavailable):
            decode({**row, "model_version": 3 - version}, delta=True)
    assert state == {"f1": {"line": 2, "function": "buy", "locals": {"y": 4}}}


@pytest.mark.parametrize("label", ["a", "\x01" * 260, "\U0001f680" * 256, "x" * 2048])
def test_size_guard(label):
    event = Event(
        "LINE", "before_line", "f1", None, label, "fn", 1, None, "complete", None, (), b"{}"
    )
    fields = asdict(event)
    expected = len(fields.pop("locals_json")) + len(encode(fields))
    for limit in (0, 512, 1024, 4096, expected - 1, expected, 131072):
        assert fits(event, limit) == (expected <= limit)
