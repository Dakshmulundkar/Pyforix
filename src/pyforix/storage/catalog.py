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


def summary(folder: Path) -> dict[str, Any]:
    with reader(folder) as db:
        result = dict(db.execute("SELECT * FROM sessions").fetchone())
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='annotation'").fetchone():
            row = db.execute("SELECT display_name,notes FROM annotation").fetchone()
            if row:
                result.update(dict(row))
        return result


def sessions() -> list[dict[str, Any]]:
    rows = []
    for path in session_root().glob("*/" + DATABASE):
        try:
            rows.append(summary(path.parent))
        except (sqlite3.Error, ValueError, OSError):
            continue
    return sorted(rows, key=lambda row: row["created_at"], reverse=True)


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
