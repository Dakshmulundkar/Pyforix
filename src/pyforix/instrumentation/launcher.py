"""Local, intentionally trusted target execution."""

import json
import runpy
import sqlite3
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from pyforix.config import load_config
from pyforix.instrumentation.tracer import Tracer
from pyforix.recording.recorder import Recorder
from pyforix.storage.catalog import session_root, summary
from pyforix.storage.database import DATABASE, check_folder, recover


def launch(
    target: str,
    module: bool,
    root: Path,
    args: list[str],
    limit: int | None,
    recording_mode: str | None = None,
    memory: bool = False,
    flight: bool = False,
    threads: bool = False,
    tasks: bool = False,
) -> int:
    folder = session_root() / str(uuid4())
    command = [
        sys.executable,
        "-P",
        "-m",
        "pyforix.instrumentation.launcher",
        str(folder),
        "module" if module else "script",
        str(root),
        str(limit or 0),
        recording_mode or "",
        str(int(memory)),
        str(int(flight)),
        str(int(threads)),
        str(int(tasks)),
        target,
        *args,
    ]
    result = subprocess.run(command, shell=False, check=False)
    try:
        check_folder(folder)
        if (folder / DATABASE).is_file():
            path = folder / "manifest.json"
            if not path.exists() or json.loads(path.read_bytes())["status"] == "recording":
                recover(folder, result.returncode)
                print("PyForix recovered interrupted session", file=sys.stderr)
            info = summary(folder)
            print(
                f"PyForix {folder.name} {info['status']} - {info['last_committed_seq']} events, "
                f"{info['partial_count']} partial, {info['gap_count']} gaps, "
                f"{info['dropped_events']} dropped",
                file=sys.stderr,
            )
    except (OSError, sqlite3.Error, ValueError, KeyError):
        print("PyForix could not recover session", file=sys.stderr)
    return result.returncode


def child() -> None:
    directory, mode, base, limit, recording_mode, memory, flight, threads, tasks, target, *args = (
        sys.argv[1:]
    )
    root = Path(base).resolve()
    try:
        cfg = load_config(
            Path("pyforix.toml"),
            (int(limit) or None) if flight == "0" else None,
            flight_events=(int(limit) or 10000) if flight == "1" else None,
            threads=True if threads == "1" else None,
            tasks=True if tasks == "1" else None,
            mode=recording_mode or None,
            memory=True if memory == "1" else None,
        )
        if cfg.memory:
            from importlib.util import find_spec

            if find_spec("psutil") is None:
                sys.exit('Memory profiling requires python -m pip install "pyforix[profiling]"')
        folder = Path(directory)
        if folder.resolve() != folder:
            raise ValueError("redirected sessions directory")
        folder.mkdir(parents=True, mode=0o700)

    except (OSError, ValueError, TypeError):
        sys.exit("PyForix could not load configuration or create private recording")
    print(
        f"PyForix recording {folder.name}. Locals may contain secrets. Review before sharing.",
        file=sys.stderr,
    )
    sink = Recorder(folder, cfg, mode)
    tracer = Tracer(root, sink)
    sys.argv = [target, *args]
    sys.path.insert(0, str(Path.cwd() if mode == "module" else Path(target).resolve().parent))
    outcome = "failed"
    exit_code: int | None = 1
    try:
        tracer.start()
        if mode == "module":
            runpy.run_module(target, run_name="__main__", alter_sys=True)
        else:
            runpy.run_path(target, run_name="__main__")
        exit_code = 0
        outcome = "completed"
    except SystemExit as err:
        code = vars(SystemExit)["code"].__get__(err)
        exit_code = code if type(code) is int else (0 if code is None or code is False else 1)
        if not -(2**63) <= exit_code < 2**63:
            exit_code = None
        outcome = (
            "completed"
            if code is None or code is False or (type(code) is int and code == 0)
            else "failed"
        )
        raise
    except KeyboardInterrupt:
        exit_code = 130
        outcome = "interrupted"
        raise
    finally:
        tracer.stop()
        sink.finish(outcome, exit_code)
        if sink.reason:
            print(f"PyForix incomplete recording ({sink.reason})", file=sys.stderr)


if __name__ == "__main__":
    child()
