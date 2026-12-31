"""Local, intentionally trusted target execution."""

import json
import os
import runpy
import sqlite3
import subprocess
import sys
from pathlib import Path
from uuid import UUID, uuid4

from pyforix.config import load_config
from pyforix.instrumentation.tracer import Tracer
from pyforix.recording.recorder import Recorder
from pyforix.storage.catalog import session_root, summary
from pyforix.storage.database import DATABASE, check_folder, reader, recover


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
    source: bool | None = None,
    verbose: bool = False,
    saved: list[UUID] | None = None,
    commit: str | None = None,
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
        "" if source is None else str(int(source)),
        str(int(verbose)),
        target,
        *args,
    ]
    result = subprocess.run(
        command,
        shell=False,
        check=False,
        env=dict(os.environ, PYFORIX_COMMIT=commit) if commit else None,
    )
    try:
        check_folder(folder)
        if (folder / DATABASE).is_file():
            path = folder / "manifest.json"
            if not path.exists() or json.loads(path.read_bytes())["status"] == "recording":
                recover(folder, result.returncode)
                print("PyForix recovered interrupted session", file=sys.stderr)
            info = summary(folder)
            with reader(folder) as db:
                if (
                    info["id"] != folder.name
                    or db.execute("SELECT coalesce(max(seq),0) FROM events").fetchone()[0]
                    != info["last_committed_seq"]
                ):
                    raise ValueError("invalid event boundary")
            if saved is not None:
                saved.append(UUID(folder.name))
            print(
                f"Target {info['outcome'] or 'unknown'} (exit {result.returncode}) | Recording saved locally",
                file=sys.stderr,
            )
            print(
                f"PyForix {folder.name} {info['status']} - {info['last_committed_seq']} events, "
                f"{info['partial_count']} partial, {info['gap_count']} gaps, "
                f"{info['dropped_events']} dropped",
                file=sys.stderr,
            )
        else:
            print("No recording saved", file=sys.stderr)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        print("PyForix could not recover session", file=sys.stderr)
    return result.returncode


def child() -> None:
    (
        directory,
        mode,
        base,
        limit,
        recording_mode,
        memory,
        flight,
        threads,
        tasks,
        source,
        verbose,
        target,
        *args,
    ) = sys.argv[1:]
    root = Path(base).resolve()
    try:
        cfg = load_config(
            Path("pyforix.toml"),
            (int(limit) or None) if flight == "0" else None,
            flight_events=(int(limit) or 10000) if flight == "1" else None,
            threads=True if threads == "1" else None,
            tasks=True if tasks == "1" else None,
            mode=recording_mode or None,
            capture_source=None if not source else source == "1",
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
    if verbose == "1":
        print("Verbose tracebacks can contain secrets.", file=sys.stderr)
    sink = Recorder(folder, cfg, mode)
    tracer = Tracer(root, sink)
    sys.argv = [target, *args]
    sys.path.insert(0, str(Path.cwd() if mode == "module" else Path(target).resolve().parent))
    outcome = "failed"
    exit_code: int | None = 1
    try:
        tracer.start()
    except RuntimeError:
        sink.reason = "trace_hook_conflict"
        sink.finish("interrupted", None)
        sys.exit("PyForix needs an unused trace and profile hook. Target did not run.")
    try:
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
        if verbose == "1":
            raise
        raise SystemExit(130) from None
    except Exception as exc:
        if verbose == "1":
            raise
        print(f"Target raised {type.__getattribute__(type(exc), '__name__')!a}", file=sys.stderr)
        tb = vars(BaseException)["__traceback__"].__get__(exc)
        while tb:
            code_obj = tb.tb_frame.f_code
            location = Path(code_obj.co_filename).absolute()
            if not code_obj.co_filename.startswith("<") and location.is_relative_to(root):
                print(
                    f"  {str(location.relative_to(root))!a}:{tb.tb_lineno} in {code_obj.co_name!a}",
                    file=sys.stderr,
                )
            tb = tb.tb_next
        if type(exc) is SyntaxError:
            print(f"  Syntax error at line {exc.lineno}", file=sys.stderr)
        print("Use --verbose for the original traceback.", file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        tracer.stop()
        sink.finish(outcome, exit_code)
        if sink.reason:
            print(f"PyForix incomplete recording ({sink.reason})", file=sys.stderr)


if __name__ == "__main__":
    child()
