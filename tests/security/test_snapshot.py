import json
import weakref

from pyforix.config import RecordingConfig
from pyforix.recording.serializer import Snapshot


def test_opaque_without_dispatch_or_reference_retention():
    calls = []

    def forbidden(*args, **kwargs):
        calls.append(1)
        raise AssertionError

    class Meta(type):
        __eq__ = __hash__ = __getattribute__ = forbidden

    class Hostile(list, metaclass=Meta):
        __repr__ = __str__ = __iter__ = __len__ = __eq__ = __getattribute__ = forbidden
        field = property(forbidden)

    obj = Hostile()
    ref = weakref.ref(obj)
    snapshot = Snapshot(RecordingConfig())
    raw, status = snapshot.capture({"obj": obj, "nested": [obj]})
    del obj
    assert ref() is None and calls == []
    assert status == "partial" and json.loads(raw)["obj"]["type"] == "opaque"


def test_nested_privacy():
    raw, status = Snapshot(RecordingConfig()).capture(
        {
            "user": [
                {"Access-To_Ken": "CANARY", b"password": "CANARY", "http.Authorization": "CANARY"}
            ],
            "secret": "CANARY",
        }
    )
    assert status == "partial" and b"CANARY" not in raw and b"redacted" in raw


def test_reference_scope_ends_at_snapshot_boundary():
    obj = []
    snapshot = Snapshot(RecordingConfig())
    first = snapshot.capture({"a": obj, "b": obj})
    second = snapshot.capture({"a": obj, "b": obj})
    assert first == second
    assert snapshot.refs == {} and not snapshot._active
