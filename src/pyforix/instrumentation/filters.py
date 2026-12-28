import sysconfig
from fnmatch import fnmatch
from pathlib import Path

from pyforix.config import RecordingConfig

EXCLUDED = (
    Path(__file__).resolve().parents[1],
    Path(sysconfig.get_path("stdlib")).resolve(),
    Path(sysconfig.get_path("platstdlib")).resolve(),
)


def source_path(filename: str, root: Path, cfg: RecordingConfig) -> str | None:
    if filename.startswith("<") or len(filename) > 4096:
        return None
    path = Path(filename).resolve()
    if not path.is_relative_to(root) or any(path.is_relative_to(p) for p in EXCLUDED):
        return None
    relative = path.relative_to(root)
    if any(
        p.casefold() in {"site-packages", "dist-packages", "venv", ".git", "__pycache__"}
        or p.casefold().startswith((".venv", ".env", ".uv-"))
        for p in relative.parts
    ):
        return None
    name = relative.as_posix()
    if any(fnmatch(name, p) for p in cfg.exclude_paths):
        return None
    return name if any(fnmatch(name, p) for p in cfg.include_paths) else None
