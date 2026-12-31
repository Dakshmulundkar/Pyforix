"""Minimal evidence slices, built exclusively from the sanitized portable representation."""

import hashlib
import html
import json
from pathlib import Path
from typing import Any

from pyforix.recording.serializer import encode
from pyforix.storage.portable import MAX_BYTES, export_json, parse, require


def evidence(
    folder: Path, start: int = 1, end: int | None = None, *, report: bool = False
) -> tuple[bytes, dict[str, Any]]:
    _, status, events = json.loads(export_json(folder))["payload"]
    stop = len(events) if end is None else end
    require(1 <= start <= stop <= len(events))
    rows = events[start - 1 : stop]
    paths: dict[str, str] = {}
    names: set[str] = set()
    hidden = 0
    included = {row[2] for row in rows if row[1] == "CALL"}
    for row in rows:
        if row[3] not in included:
            row[3] = None
        row[4] = paths.setdefault(row[4], f"file-{len(paths) + 1}.py")
        names.update(row[8])
        hidden += sum(x["type"] == "redacted" for x in row[8].values())
    if report:
        output = [
            "<!doctype html><meta charset=utf-8><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none';style-src 'unsafe-inline'\">",
            "<title>PyForix · Evidence</title><style>body{background:#101219;color:#eef1fa;font:16px system-ui;margin:5%}a{color:#bcfb87}article{padding:1em;border-top:1px solid #444}article:target{background:#253234}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style>",
            f"<h1>PyForix · {html.escape(status)} run</h1><p>Events {start}–{stop}. Partial evidence. Paths replaced. Source, notes and text values excluded. {hidden} masked bindings. Names and numbers may be sensitive.</p>",
        ]
        for n, row in enumerate(rows, start):
            _, kind, frame, _, file, fn, line, exc, values = row
            heading = html.escape(f"{kind} · {fn} · {file} L{line} · {frame} {exc or ''}")
            output.append(f'<article id="e{n}"><a href="#e{n}">#{n}</a> {heading}')
            if n > start:
                output.append(f'<a href="#e{n - 1}">Previous</a>')
            if n < stop:
                output.append(f'<a href="#e{n + 1}">Next</a>')
            display = {
                k: v.get("value", None if v["type"] == "null" else "[masked]")
                for k, v in values.items()
            }
            output.append("<pre>" + html.escape(json.dumps(display, indent=2)) + "</pre></article>")
        raw = "\n".join(output).encode()
    else:
        payload = [1, status, rows]
        raw = encode({"payload": payload, "sha256": hashlib.sha256(encode(payload)).hexdigest()})
        parse(raw)
    require(len(raw) <= MAX_BYTES)
    return raw, {
        "events": [start, stop],
        "files": list(paths.values()),
        "bindings": sorted(names),
        "masked": hidden,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
