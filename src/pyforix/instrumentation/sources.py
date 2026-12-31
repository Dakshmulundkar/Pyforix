"""Opt-in, bounded structural source view. Never queue raw source."""

import io
import token
import tokenize
from pathlib import Path

from pyforix.config import RecordingConfig
from pyforix.security.redaction import sensitive


def capture(root: Path, name: str, cfg: RecordingConfig) -> tuple[str | None, str]:
    if not cfg.capture_source:
        return None, "omitted"
    try:
        path = root / name
        if not path.is_relative_to(root) or path.resolve() != path or not path.is_file():
            return None, "unavailable"
        with path.open("rb") as stream:
            raw = stream.read(16385)
        return masked(raw, cfg)
    except (OSError, ValueError):
        return None, "unavailable"


def masked(raw: bytes, cfg: RecordingConfig) -> tuple[str | None, str]:
    """Apply the recording policy to a bounded file or opt-in local Git blob."""
    try:
        if len(raw) > 16384:
            return None, "oversize"
        text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        lines = text.split("\n")
        hidden: set[int] = set()
        start = None
        mask = False
        for t in tokenize.generate_tokens(io.StringIO(text).readline):
            # A sensitive name or dictionary key can be separated from its
            # value by continuations. Mask through the logical newline.
            if t.type in (token.NEWLINE, token.ENDMARKER):
                if mask and start is not None:
                    hidden.update(range(start, t.end[0] + 1))
                start = None
                mask = False
                continue
            if t.type in (token.NL, token.INDENT, token.DEDENT):
                continue
            if start is None and t.type != token.COMMENT:
                start = t.start[0]
            if (
                t.type in (token.STRING, token.ERRORTOKEN)
                or token.tok_name[t.type].startswith("FSTRING")
                or (t.type == token.NAME and sensitive(t.string, cfg.exclude_variables))
            ):
                mask = True
            if t.type == token.COMMENT:
                index = t.start[0] - 1
                lines[index] = lines[index][: t.start[1]].rstrip() or "# omitted"
        view = "\n".join("# omitted" if i in hidden else s for i, s in enumerate(lines, 1))
        if len(view.encode("ascii", "backslashreplace")) > cfg.max_event_bytes // 2:
            return None, "oversize"
        return view, "sanitized"
    except (ValueError, tokenize.TokenError, SyntaxError):
        return None, "unsupported"
    except OSError:
        return None, "unavailable"
