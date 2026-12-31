import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer

from pyforix import __version__
from pyforix.config import settings
from pyforix.instrumentation.launcher import launch
from pyforix.project import profile_edit, project
from pyforix.replay.engine import Replay
from pyforix.storage.catalog import delete, folder_for, session_root, sessions, summary
from pyforix.storage.database import recover
from pyforix.storage.portable import MAX_BYTES, export_json, import_json

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)


def require_extra(extra: str, *modules: str) -> None:
    if any(find_spec(module) is None for module in modules):
        typer.echo(f'Install this feature with python -m pip install "pyforix[{extra}]"', err=True)
        raise typer.Exit(1)


@app.callback(invoke_without_command=True)
def main(version: bool = typer.Option(False, "--version", is_eager=True)) -> None:
    """PyForix local execution forensics."""
    if version:
        typer.echo(__version__)
        raise typer.Exit()


@app.command(context_settings={"allow_extra_args": True})
def record(
    ctx: typer.Context,
    target: str = typer.Argument(...),
    mode: str | None = None,
    memory: bool = False,
    flight_recorder: bool = False,
    threads: bool = False,
    tasks: bool = False,
    source: bool | None = typer.Option(
        None, "--source/--no-source", help="Override masked source capture for this run."
    ),
    verbose: bool = typer.Option(
        False, "--verbose", help="Print full tracebacks (may include secrets)."
    ),
    git: bool = typer.Option(
        False,
        "--git",
        help="Label a matching local HEAD script and enable its history with --open.",
    ),
    viewer: bool = typer.Option(False, "--open", help="Start the local dashboard after recording."),
    module: bool = typer.Option(False, "--module", "-m"),
    root: Annotated[Path | None, typer.Option("--root", exists=True, file_okay=False)] = None,
    max_events: int | None = typer.Option(None, min=1, max=1_000_000),
) -> None:
    """Run a trusted script or --module NAME. Pass program arguments after --."""
    if memory:
        require_extra("profiling", "psutil")
    if module:
        if not all(p.isidentifier() for p in target.split(".")):
            raise typer.BadParameter("expected dotted module name")
        base = root or Path.cwd()
    else:
        path = Path(target).resolve()
        base = root or path.parent
        if (
            not path.is_file()
            or path.suffix.lower() not in (".py", ".pyw")
            or not path.is_relative_to(base.resolve())
        ):
            raise typer.BadParameter("expected a Python script under the selected root")
    try:
        settings(Path("pyforix.toml"))
    except (OSError, ValueError) as exc:
        raise typer.BadParameter("Check project storage and loopback settings") from exc
    commit = None
    if git:
        from pyforix.analysis.git_history import GitHistory

        if module:
            raise typer.BadParameter("Use --git with a tracked Python file")
        try:
            commit = GitHistory(Path(target)).label()
        except (ValueError, OSError) as exc:
            raise typer.BadParameter(
                "Use an unchanged, tracked Python file up to 16 KiB in a trusted local repository."
            ) from exc
    saved: list[UUID] = []
    code = launch(
        target,
        module,
        base.resolve(),
        ctx.args,
        max_events,
        mode,
        memory,
        flight_recorder,
        threads,
        tasks,
        source,
        verbose,
        saved,
        commit,
    )
    if viewer and saved:
        try:
            dashboard(None, True, "127.0.0.1", saved[0], Path(target) if git else None)
        except (typer.Exit, KeyboardInterrupt):
            typer.echo(f"Reopen with pyforix dashboard --session {saved[0]}", err=True)
    raise typer.Exit(code if code >= 0 else 128 - code)


@app.command("recover")
def recover_session(session_id: UUID) -> None:
    """Verify a local session and mark an orphaned recording interrupted."""
    folder = session_root() / str(session_id)
    try:
        result = recover(folder)
    except (OSError, ValueError, sqlite3.Error) as exc:
        typer.echo(
            "Recovery refused. Check session ID, writer activity and database integrity.", err=True
        )
        raise typer.Exit(1) from exc
    typer.echo(f"{session_id} {result['status']} through sequence {result['last_committed_seq']}")


manage = typer.Typer(no_args_is_help=True)
app.add_typer(manage, name="sessions")


@contextmanager
def operation() -> Iterator[None]:
    try:
        yield
    except (sqlite3.Error, OSError, ValueError, OverflowError) as exc:
        typer.echo(
            "Operation failed. Check the session, scope, data limits and file access.", err=True
        )
        raise typer.Exit(1) from exc


@manage.command("list")
def list_sessions() -> None:
    with operation():
        typer.echo(json.dumps(sessions()))


@manage.command("show")
def show(session_id: UUID) -> None:
    with operation():
        typer.echo(json.dumps(summary(folder_for(session_id))))


@manage.command("search")
def search_all(
    text: str = "",
    grouped: bool = False,
    project_label: str | None = None,
    reviewed_pass: UUID | None = None,
) -> None:
    """Find sessions across the catalog or group their latest exceptions."""
    from pyforix.analysis.investigate import groups
    from pyforix.storage.catalog import search_sessions

    with operation():
        rows = search_sessions(text)
        if project_label:
            rows = [r for r in rows if r.get("context", {}).get("project") == project_label]
        if reviewed_pass:
            baseline = summary(folder_for(reviewed_pass))
            if (
                not project_label
                or baseline.get("context", {}).get("project") != project_label
                or baseline["status"] != "completed"
            ):
                raise typer.BadParameter(
                    "Choose a completed pass with the same explicit --project-label"
                )
            matches = groups(rows)
            for group in matches:
                group["seen_before_and_after"] = (
                    group["first_seen"] < baseline["created_at"] < group["last_seen"]
                )
            typer.echo(json.dumps(matches))
            return
        typer.echo(json.dumps(groups(rows) if grouped else rows))


@manage.command("prune")
def retention(
    days: int | None = None, keep: int | None = None, apply: bool = typer.Option(False, "--apply")
) -> None:
    """Preview closed recordings exceeding either limit. Only --apply deletes."""
    from pyforix.storage.retention import prune

    with operation():
        typer.echo(json.dumps(prune(days=days, keep=keep, apply=apply)))


@app.command("origin")
def origin(session_id: UUID, frame: str, name: str, seq: int) -> None:
    """Inspect possible input bindings at a recorded event."""
    from pyforix.analysis.investigate import lineage

    with operation():
        typer.echo(json.dumps(lineage(folder_for(session_id), frame, name, seq)))


@app.command("breakpoint")
def seek_condition(session_id: UUID, condition: str, seq: int = 0, reverse: bool = False) -> None:
    """Find the next or previous matching historical event."""
    from pyforix.query.executor import query_page

    with operation():
        result = query_page(
            folder_for(session_id), "FIND EVENTS WHERE " + condition, pivot=seq, reverse=reverse
        )
        typer.echo(json.dumps(result["items"]))


@manage.command("delete")
def remove(session_id: UUID, yes: bool = False) -> None:
    if not yes:
        typer.confirm("Delete this finished session?", abort=True)
    with operation():
        delete(session_id)


@app.command("inspect")
def inspect_event(
    session_id: UUID, event: int = typer.Option(..., min=1), step: str | None = None
) -> None:
    with operation():
        replay = Replay(folder_for(session_id))
        seq = replay.move(event, step) if step else event
        typer.echo(json.dumps(replay.at(seq) if seq else None))


@app.command("history")
def history(session_id: UUID, frame: str, name: str, after: int = 0, limit: int = 100) -> None:
    with operation():
        typer.echo(json.dumps(Replay(folder_for(session_id)).history(frame, name, after, limit)))


@app.command("export")
def export_recording(
    session_id: UUID,
    output: Annotated[Path | None, typer.Option()] = None,
    format: str = "json",
    sanitize: bool = typer.Option(True, "--sanitize"),
) -> None:
    """Export sanitized numeric observations. Review before sharing."""
    if format != "json" or not sanitize:
        raise typer.BadParameter("Only sanitized JSON export is available")
    typer.echo("Review exported names, paths and numbers before sharing.", err=True)
    output = output or Path(f"{session_id}.pyforix")
    if output.exists():
        raise typer.BadParameter("Export already exists. Select a new path with --output.")
    with operation():
        raw = export_json(folder_for(session_id))
        with output.open("xb") as f:
            f.write(raw)
        typer.echo(str(output))


@app.command("import")
def import_recording(path: Path) -> None:
    with operation(), path.open("rb") as f:
        typer.echo(import_json(f.read(MAX_BYTES + 1)))


@app.command()
def dashboard(
    port: Annotated[int | None, typer.Option(min=1024, max=65535)] = None,
    browser: bool = True,
    host: str = "127.0.0.1",
    session: UUID | None = None,
    git_file: Annotated[
        Path | None,
        typer.Option(
            "--git-file",
            exists=True,
            dir_okay=False,
            help="Allow masked history for one trusted local Python file.",
        ),
    ] = None,
) -> None:
    """Start the authenticated loopback dashboard."""
    require_extra("web", "fastapi", "pydantic", "uvicorn")
    from pyforix.api.server import serve

    if host != "127.0.0.1":
        raise typer.BadParameter("Only 127.0.0.1 is supported")
    try:
        route = ""
        if session:
            from pyforix.storage.database import reader

            with reader(folder_for(session)) as db:
                seq = db.execute(
                    "SELECT coalesce(min(seq),(SELECT last_committed_seq FROM sessions)) FROM exceptions"
                ).fetchone()[0]
            route = f"sessions/{session}/explorer?seq={seq}"
        serve(
            port or settings(Path("pyforix.toml")).get("server", {}).get("port", 8000),
            browser,
            route,
            git_file,
        )
    except OSError as exc:
        typer.echo(
            "Cannot start local dashboard. Check the port and private launch directory.", err=True
        )
        raise typer.Exit(1) from exc
    except (RuntimeError, ValueError, sqlite3.Error) as exc:
        typer.echo(
            "Check loopback configuration, Git file history, profile and dashboard assets.",
            err=True,
        )
        raise typer.Exit(1) from exc


@app.command("analyze")
def analysis(session_id: UUID, format: str = "json") -> None:
    if format != "json":
        raise typer.BadParameter("Select --format json")
    from pyforix.analysis.exceptions import analyze

    with operation():
        typer.echo(json.dumps(analyze(folder_for(session_id))))


@app.command("compare")
def comparison(
    baseline: UUID, candidate: UUID, test: str | None = None, format: str = "json"
) -> None:
    if format != "json":
        raise typer.BadParameter("Select --format json")
    from pyforix.analysis.comparison import compare

    with operation():
        typer.echo(json.dumps(compare(folder_for(baseline), folder_for(candidate), test=test)))


@app.command("query")
def search(session_id: UUID, expression: str, cursor: int = 0) -> None:
    from pyforix.query.executor import QueryError, query_page

    with operation():
        try:
            typer.echo(json.dumps(query_page(folder_for(session_id), expression, cursor)))
        except QueryError as exc:
            raise typer.BadParameter(str(exc)) from exc


@app.command("metrics")
def metric_report(session_id: UUID) -> None:
    from pyforix.analysis.profiling import metrics

    with operation():
        typer.echo(json.dumps(metrics(folder_for(session_id))))


@app.command("flaky")
def flaky(node: str, runs: int = 10, timeout: int = 60) -> None:
    """Repeat one explicitly selected local pytest node. Side effects repeat too."""
    require_extra("pytest", "pytest")
    from pyforix.analysis.flaky import experiment

    typer.echo("Repeated local execution may repeat external side effects.", err=True)
    with operation():
        typer.echo(json.dumps(experiment(node, runs, timeout)))


@app.command("report")
def report(
    session_id: UUID,
    output: Annotated[Path, typer.Option()],
    baseline: UUID | None = None,
    fail_on_difference: bool = False,
) -> None:
    """Write sanitized JSON, Markdown, HTML and checksums into a new directory."""
    from pyforix.reporting.reports import generate

    if fail_on_difference and not baseline:
        raise typer.BadParameter("comparison gate requires a baseline")
    with operation():
        data = generate(folder_for(session_id), folder_for(baseline) if baseline else None, output)
        if fail_on_difference:
            if data["comparison"]["comparability"] == "incompatible":
                raise typer.Exit(4)
            if data["comparison"]["difference_count_bounded"]:
                raise typer.Exit(3)


@app.command()
def init(profile: str = "standard", yes: bool = False) -> None:
    """Preview or save a private, standard or source profile."""
    with operation():
        state = project()
        rev = state["revision"]
        typer.echo(f"Project {state['directory']} | Next recordings only")
        typer.echo(profile_edit(profile, rev))
        typer.echo("Capture may contain secrets. Targets and callbacks can use the network.")
        if yes or (sys.stdin.isatty() and typer.confirm("Save these settings in pyforix.toml?")):
            profile_edit(profile, rev, True)
            typer.echo("Saved pyforix.toml")
        else:
            typer.echo("Preview only. Use --yes to save.")


@app.command()
def doctor(sanitized: bool = False) -> None:
    """Check this interpreter and local capture settings without contacting a service."""
    with operation():
        info = project()
        if not sanitized:
            typer.echo(
                f"Interpreter {sys.executable} | Project {info['directory']} | Storage {info['storage']}"
            )
        typer.echo(
            f"PyForix {__version__} | Python {sys.version.split()[0]} | trace hook {sys.gettrace() is not None}"
        )
        for feature, modules in {
            "web": ["fastapi", "uvicorn", "pydantic"],
            "pytest": ["pytest"],
            "profiling": ["psutil"],
        }.items():
            if all(find_spec(m) for m in modules):
                typer.echo(feature + " available")
            else:
                typer.echo(f'{feature} missing. Use python -m pip install "pyforix[{feature}]"')
        typer.echo("Priority CLI > environment > pyforix.toml > defaults")
        typer.echo(
            f"Overrides {info['overrides']} | {info['mode']} | source {info['source']} | locals {info['variables']}"
        )
        root = session_root()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        from uuid import uuid4

        probe = root / str(uuid4())
        probe.mkdir(mode=0o700)
        try:
            with (probe / "probe").open("xb") as writer:
                writer.write(b"1")
        finally:
            (probe / "probe").unlink(missing_ok=True)
            probe.rmdir()
        typer.echo(
            f"Storage writable | session limit {info['budget']} bytes | free {info['free']} bytes"
        )


@app.command()
def demo(browser: bool = True) -> None:
    """Record two bundled synthetic examples in disposable, isolated storage."""
    require_extra("web", "fastapi", "uvicorn")
    examples = {
        "fixed.py": 'def withdraw(balance: int, amount: int) -> int:\n    if amount > balance:\n        raise ValueError("insufficient balance")\n    balance -= amount\n    return balance\n\n\nif __name__ == "__main__":\n    assert withdraw(10_000, 2_000) == 8_000\n',
        "buggy.py": '"""Intentional duplicate withdrawal for tracing exercises."""\n\n\ndef withdraw(balance: int, amount: int) -> int:\n    if amount > balance:\n        raise ValueError("insufficient balance")\n    balance -= amount\n    balance -= amount  # BUG\n    return balance\n\n\nif __name__ == "__main__":\n    assert withdraw(10_000, 2_000) == 8_000\n',
    }
    with tempfile.TemporaryDirectory() as directory:
        typer.echo(
            "Banking example. Expect an assertion in buggy.py. Exit to delete both recordings."
        )
        env = dict(os.environ, PYFORIX_HOME=directory)
        for key in (
            "PYFORIX_MODE",
            "PYFORIX_MAX_EVENTS",
            "PYFORIX_PROJECT",
            "PYFORIX_RELEASE",
            "PYFORIX_COMMIT",
            "PYTHONOPTIMIZE",
        ):
            env.pop(key, None)
        command = [sys.executable, "-P", "-m", "pyforix"]
        for name, code in examples.items():
            (Path(directory) / name).write_text(code, encoding="utf8")
            run = subprocess.run(
                [*command, "record", "--source", name], cwd=directory, env=env, check=False
            )
            if run.returncode != int(name == "buggy.py"):
                raise typer.Exit(1)
        result = subprocess.run(
            [*command, "dashboard", "--browser" if browser else "--no-browser"],
            cwd=directory,
            env=env,
            check=False,
        )
        raise typer.Exit(result.returncode)


@app.command()
def case(
    session_id: UUID,
    start: int = 1,
    end: int | None = None,
    html: bool = False,
    output: Path | None = None,
) -> None:
    """Preview sanitized evidence. Use --output to write. Portable slices need complete calls."""
    from pyforix.reporting.case import evidence

    with operation():
        raw, preview = evidence(folder_for(session_id), start, end, report=html)
        typer.echo(json.dumps(preview))
        typer.echo(
            "Review numbers and identifiers before sharing. Imports renumber events from 1.",
            err=True,
        )
        if output:
            if output.suffix.lower() != (".html" if html else ".pyforix"):
                raise typer.BadParameter("Use .html with --html or .pyforix for import")
            with output.open("xb") as stream:
                stream.write(raw)


@app.command()
def explain(
    session_id: UUID,
    frame: str,
    name: str,
    expected: str | None = None,
    baseline: UUID | None = None,
) -> None:
    """Follow scalar changes, optionally comparing a trusted pass and expected final value."""
    from pyforix.analysis.values import explain as inspect_value

    with operation():
        typer.echo(
            json.dumps(
                inspect_value(
                    folder_for(session_id),
                    frame,
                    name,
                    folder_for(baseline) if baseline else None,
                    expected,
                )
            )
        )
