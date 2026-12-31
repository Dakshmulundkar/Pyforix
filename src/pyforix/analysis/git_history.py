"""Read only an explicitly authorized local file. Never run a revision or switch branches."""

import difflib
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from pyforix.config import load_config
from pyforix.instrumentation.sources import masked
from pyforix.storage.database import reader

HASH = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


class GitHistory:
    def __init__(self, file: Path):
        self.file = file.absolute()
        if (
            self.file.resolve() != self.file
            or not self.file.is_file()
            or self.file.suffix.lower() != ".py"
            or ":" in file.name
            or "\\" in file.name
            or not file.name.isprintable()
        ):
            raise ValueError("Choose a regular Python file")
        program = shutil.which("git")
        if not program:
            raise ValueError("Git unavailable")
        self.program = program
        self.config = Path.cwd() / "pyforix.toml"
        self.head = self._git("rev-parse", "--verify", "HEAD").decode("ascii").strip()
        if not HASH.fullmatch(self.head):
            raise ValueError("Invalid commit")
        history = self._git(
            "log", "--no-show-signature", "--format=%H %cs", "-n", "30", self.head, "--", file.name
        )
        self.revisions: dict[str, str] = {self.head: "HEAD"}
        for row in history.decode("ascii").splitlines():
            sha, date = row.split(" ", 1)
            if HASH.fullmatch(sha) and re.fullmatch(r"\d{4}-\d\d-\d\d", date):
                self.revisions.setdefault(sha, date)
        if not history:
            raise ValueError("No history")

    def _git(self, *args: str) -> bytes:
        env = {
            key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")
        }
        env.update(
            GIT_ALLOW_PROTOCOL="",
            GIT_NO_LAZY_FETCH="1",
            GIT_TERMINAL_PROMPT="0",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_OPTIONAL_LOCKS="0",
        )
        try:
            return subprocess.run(
                [
                    self.program,
                    "--no-pager",
                    "--no-replace-objects",
                    "--literal-pathspecs",
                    "-c",
                    "core.fsmonitor=false",
                    "-c",
                    "log.showSignature=false",
                    *args,
                ],
                cwd=self.file.parent,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=4,
                check=True,
            ).stdout
        except (subprocess.SubprocessError, OSError) as exc:
            raise ValueError("Local revision unavailable") from exc

    def blob(self, sha: str) -> bytes:
        if sha not in self.revisions:
            raise ValueError("Unknown revision")
        entry = self._git("ls-tree", "-z", sha, "--", self.file.name).split(b"\t", 1)[0]
        mode, kind, oid = entry.decode("ascii").split()
        if mode not in ("100644", "100755") or kind != "blob" or not HASH.fullmatch(oid):
            raise ValueError("Not a regular file")
        if int(self._git("cat-file", "-s", oid)) > 16384:
            raise ValueError("Source exceeds capture limit")
        return self._git("cat-file", "blob", oid)

    def label(self) -> str:
        with self.file.open("rb") as stream:
            data = stream.read(16385)
        if data.replace(b"\r\n", b"\n") != self.blob(self.head).replace(b"\r\n", b"\n"):
            raise ValueError("Working file differs from HEAD")
        return self.head

    def compare(self, folder: Path, sha: str) -> dict[str, Any]:
        with reader(folder) as db:
            rows = db.execute(
                """SELECT relative_path,content_text FROM sources
                WHERE capture_status='sanitized' AND content_text IS NOT NULL
                AND (relative_path=? OR substr(relative_path,-length(?))=?) LIMIT 2""",
                (self.file.name, "/" + self.file.name, "/" + self.file.name),
            ).fetchall()
        if len(rows) != 1:
            raise ValueError("Need a single captured revision of this file")
        code, _ = masked(self.blob(sha), load_config(self.config))
        if code is None:
            raise ValueError("Unavailable source")
        before = code.splitlines()
        after = rows[0][1].splitlines()
        if max(len(before), len(after)) > 1500:
            raise ValueError("Too many lines")
        lines = list(
            difflib.unified_diff(before, after, fromfile=sha[:12], tofile="recording", lineterm="")
        )
        return {"lines": lines, "revision": sha}
