import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer

from pyforix import __version__
from pyforix.config import settings
from pyforix.instrumentation.launcher import launch
from pyforix.replay.engine import Replay
from pyforix.storage.catalog import delete, folder_for, session_root, sessions, summary
from pyforix.storage.database import recover
from pyforix.storage.portable import MAX_BYTES, export_json, import_json

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)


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
    module: bool = typer.Option(False, "--module", "-m"),
    root: Annotated[Path | None, typer.Option("--root", exists=True, file_okay=False)] = None,
    max_events: int | None = typer.Option(None, min=1, max=1_000_000),
) -> None:
    """Run a trusted script or --module NAME. Pass program arguments after --."""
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
    )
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
) -> None:
    """Start the authenticated loopback dashboard."""
    from pyforix.api.server import serve

    if host != "127.0.0.1":
        raise typer.BadParameter("Only 127.0.0.1 is supported")
    try:
        serve(port or settings(Path("pyforix.toml")).get("server", {}).get("port", 8000), browser)
    except OSError as exc:
        typer.echo(
            "Cannot start local dashboard. Check the port and private launch directory.", err=True
        )
        raise typer.Exit(1) from exc
    except (RuntimeError, ValueError) as exc:
        typer.echo("Check loopback configuration, profile and dashboard assets.", err=True)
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
