import os
import sqlite3
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from platformdirs import user_data_path

from pyforix.config import settings
from pyforix.storage.database import DATABASE, lease, reader


def session_root() -> Path:
    return (
        Path(
            os.environ.get("PYFORIX_HOME")
            or settings(Path("pyforix.toml")).get("storage", {}).get("home")
            or user_data_path("pyforix", appauthor=False)
        ).resolve()
        / "sessions"
    )


def new_folder(directory: Path | None = None) -> Path:
    path = (directory or session_root()) / str(uuid4())
    if path.resolve() != path:
        raise ValueError("redirected sessions folder")
    path.mkdir(parents=True, mode=0o700)
    return path


def folder_for(key: str | UUID) -> Path:
    return session_root() / str(UUID(str(key)))


def summary(folder: Path, *, include_source: bool = False) -> dict[str, Any]:
    with reader(folder) as db:
        sql = "SELECT * FROM sessions"
        if include_source:
            sql = """SELECT sessions.*,
                (SELECT relative_path FROM sources ORDER BY id LIMIT 1) AS first_source
                FROM sessions"""
        result = dict(db.execute(sql).fetchone())
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='build_context'").fetchone():
            result["context"] = dict(db.execute("SELECT name,value FROM build_context LIMIT 5"))
        if include_source:
            from pyforix.analysis.investigate import signature

            result["issue"] = signature(db)
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='annotation'").fetchone():
            row = db.execute("SELECT display_name,notes FROM annotation").fetchone()
            if row:
                result.update(dict(row))
        return result


def sessions(*, include_source: bool = False) -> list[dict[str, Any]]:
    rows = []
    for path in session_root().glob("*/" + DATABASE):
        try:
            rows.append(summary(path.parent, include_source=include_source))
        except (sqlite3.Error, ValueError, OSError):
            continue
    return sorted(rows, key=lambda row: row["created_at"], reverse=True)


def search_sessions(text: str = "", status: str | None = None) -> list[dict[str, Any]]:
    term = text.strip().casefold()
    return [
        row
        for row in sessions(include_source=True)
        if (not status or row["status"] == status)
        and any(
            term in str(value).casefold()
            for value in (
                *(
                    row.get(k)
                    for k in (
                        "id",
                        "first_source",
                        "target_display",
                        "display_name",
                        "notes",
                        "status",
                    )
                    if row.get(k)
                ),
                *row.get("context", {}).values(),
                *(row.get("issue") or {}).values(),
            )
        )
    ]


def delete(key: str | UUID) -> None:
    folder = folder_for(key)
    with lease(folder):
        if summary(folder)["status"] == "recording":
            raise ValueError("active session")
        allowed = {
            DATABASE,
            DATABASE + "-wal",
            DATABASE + "-shm",
            "manifest.json",
            "manifest.tmp",
            "preferences.json",
            "preferences.tmp",
            "writer.lock",
        }
        if any(
            p.name not in allowed or not p.is_file() or p.is_symlink() for p in folder.iterdir()
        ):
            raise ValueError("unexpected files")
        for name in allowed - {"writer.lock"}:
            (folder / name).unlink(missing_ok=True)
    (folder / "writer.lock").unlink()
    folder.rmdir()


def annotate(key: UUID, display_name: str, notes: str) -> None:
    from pyforix.storage.database import writable

    folder = folder_for(key)
    with lease(folder):
        if summary(folder)["status"] == "recording":
            raise ValueError("active recording")
        with writable(folder, create=False) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS annotation(id INTEGER PRIMARY KEY CHECK(id=1),display_name TEXT NOT NULL,notes TEXT NOT NULL)"
            )
            db.execute("INSERT OR REPLACE INTO annotation VALUES(1,?,?)", (display_name, notes))


def comparison_choices(key: UUID) -> list[dict[str, Any]]:
    """Prefer the newest earlier run of this file within the same project."""
    rows = sessions(include_source=True)
    current = next((s for s in rows if s["id"] == str(key)), None)
    if not current:
        raise ValueError("Missing candidate")
    project = current.get("context", {}).get("project")
    options = []
    fields = ("id", "status", "created_at", "display_name", "first_source", "target_display")
    for row in rows:
        if (
            row is current
            or row["status"] not in ("completed", "failed")
            or not row["last_committed_seq"]
        ):
            continue
        scope = row.get("context", {})
        earlier = row["created_at"] < current["created_at"]
        same = (
            project == scope.get("project")
            and bool(current.get("first_source"))
            and row.get("first_source") == current["first_source"]
        )
        item = {k: row.get(k) for k in fields}
        item.update(
            context={k: scope[k] for k in ("project", "commit") if k in scope},
            related=same,
            earlier=earlier,
        )
        options.append(item)
    options.sort(
        key=lambda r: (r["related"] and r["earlier"], r["related"], r["earlier"]), reverse=True
    )
    return options
