"""Restricted, revision-checked edits to the current project's recording profile."""

import hashlib
import os
import re
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import Any

from pyforix.config import load_config, settings
from pyforix.storage.catalog import session_root

PROFILES = {
    "private": ("lightweight", False, False),
    "standard": ("standard", True, False),
    "source": ("standard", True, True),
}
_lock = Lock()


@contextmanager
def _exclusive_save(path: Path, save: bool) -> Iterator[None]:
    if not save:
        yield
        return
    lock = path.with_name(".pyforix.toml.lock")
    with lock.open("xb"):
        pass
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def _read(path: Path) -> bytes:
    if path.is_symlink() or path.resolve() != path or path.is_junction():
        raise ValueError("redirected configuration")
    if not path.exists():
        return b""
    if not path.is_file() or path.stat().st_size > 131072:
        raise ValueError("unsupported configuration")
    return path.read_bytes()


def project() -> dict[str, Any]:
    path = Path.cwd() / "pyforix.toml"
    raw = _read(path)
    cfg = load_config(path)
    home = session_root()
    return {
        "directory": str(path.parent),
        "storage": str(home),
        "exists": path.exists(),
        "revision": hashlib.sha256(raw).hexdigest(),
        "mode": cfg.mode,
        "source": cfg.capture_source,
        "variables": cfg.capture_locals,
        "globals": cfg.capture_globals,
        "events": cfg.max_events,
        "budget": cfg.max_session_bytes,
        "free": shutil.disk_usage(next(p for p in (home, *home.parents) if p.exists())).free,
        "overrides": [
            k for k in ("PYFORIX_MODE", "PYFORIX_MAX_EVENTS", "PYFORIX_HOME") if k in os.environ
        ],
    }


def profile_edit(
    profile: str,
    revision: str,
    save: bool = False,
    events: int | None = None,
    budget: int | None = None,
) -> str:
    if profile not in PROFILES:
        raise ValueError("unknown profile")
    mode, variables, source = PROFILES[profile]
    changes: dict[str, Any] = {
        "mode": mode,
        "capture_locals": variables,
        "capture_globals": False,
        "capture_source": source,
    }
    if events is not None:
        changes["max_events"] = events
    if budget is not None:
        changes["max_session_bytes"] = budget
    path = Path.cwd() / "pyforix.toml"
    with _lock, _exclusive_save(path, save):
        raw = _read(path)
        if hashlib.sha256(raw).hexdigest() != revision:
            raise ValueError("configuration changed")
        original = settings(path)
        load_config(path)
        original.setdefault("recording", {}).update(changes)
        text = raw.decode("utf-8-sig")
        nl = "\r\n" if "\r\n" in text else "\n"
        if '"""' in text or "'''" in text:
            raise ValueError("edit multiline configuration manually")
        section = re.search(r"(?m)^[ \t]*\[recording\][ \t]*(?:#[^\n]*)?\r?$", text)
        if section is None:
            text += (nl if text and not text.endswith("\n") else "") + "[recording]" + nl
            start = len(text)
        else:
            start = section.end()
            if start == len(text):
                text += nl
                start = len(text)
            else:
                start += 1
        end = re.search(r"(?m)^[ \t]*\[", text[start:])
        stop = start + end.start() if end else len(text)
        body = text[start:stop]
        preview = []
        for key, value in changes.items():
            literal = f'"{value}"' if type(value) is str else str(value).lower()
            line = f"{key} = {literal}"
            preview.append(line)
            body, n = re.subn(
                rf"(?m)^[ \t]*{key}[ \t]*=[ \t]*[^#\r\n]*?(?=[ \t]*(?:#|\r?$))", line, body
            )
            if not n:
                body = line + nl + body
        content = (text[:start] + body + text[stop:]).encode(
            "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
        )
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
                stream.close()
                if settings(tmp) != original or load_config(tmp).mode != mode:
                    raise ValueError("conflicting settings or environment")
                if save:
                    if _read(path) != raw:
                        raise ValueError("configuration changed")
                    if path.exists():
                        if not os.access(path, os.W_OK):
                            raise ValueError("read-only")
                        os.replace(tmp, path)
                    else:
                        os.link(tmp, path)
            finally:
                stream.close()
                tmp.unlink(missing_ok=True)
        return "\n".join(preview)
