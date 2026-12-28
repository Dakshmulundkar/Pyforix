import hashlib

from pyforix.config import RecordingConfig
from pyforix.instrumentation.sources import capture


def test_source_policy(tmp_path):
    path = tmp_path / "app.py"
    path.write_text("password=123\nx='CANARY'\n# CANARY\ncode=2\n")
    assert capture(tmp_path, path.name, RecordingConfig()) == (None, "omitted")
    cfg = RecordingConfig(capture_source=True)
    view, status = capture(tmp_path, path.name, cfg)
    assert status == "sanitized"
    assert view == "# omitted\n# omitted\n# omitted\ncode=2\n"
    before = hashlib.sha256(view.encode()).digest()
    path.write_text("password=123\nx='CANARY'\n# CANARY\ncode=3\n")
    assert hashlib.sha256(capture(tmp_path, path.name, cfg)[0].encode()).digest() != before
    path.write_bytes(b"x" * 20000)
    assert capture(tmp_path, path.name, cfg) == (None, "oversize")
    assert capture(tmp_path, "missing.py", cfg) == (None, "unavailable")


def test_multiline_secret_masking(tmp_path):
    path = tmp_path / "app.py"
    code = 'password = (\n    741852963\n)\nconfig = {\n    "token":\n    741852963\n}\nsafe = 2\n'
    path.write_text(code)
    view, status = capture(tmp_path, path.name, RecordingConfig(capture_source=True))
    assert status == "sanitized"
    assert "741852963" not in view
    assert view.count("\n") == code.count("\n")
    assert view.endswith("safe = 2\n")
