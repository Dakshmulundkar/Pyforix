import json
import os
import secrets
import sqlite3
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from pyforix import __version__
from pyforix.replay.engine import Replay
from pyforix.storage.catalog import annotate, delete, folder_for, search_sessions, summary
from pyforix.storage.database import reader
from pyforix.storage.portable import MAX_BYTES, export_json, import_json
from pyforix.storage.repository import StateUnavailable

Limit = Annotated[int, Query(ge=1, le=1000)]
Cursor = Annotated[int, Query(ge=0, le=2**31)]
STATIC = Path(__file__).parent / "static"


def error(code: int, message: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": str(uuid4())}}, status_code=code
    )


def page(items: list[Any], cursor: int, limit: int) -> dict[str, Any]:
    more = len(items) > limit
    return {
        "items": items[:limit],
        "next_cursor": cursor + limit if more else None,
        "has_more": more,
    }


class Search(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expression: str = Field(min_length=1, max_length=1024)
    cursor: int = Field(default=0, ge=0, le=10000)


class Annotation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str = Field(max_length=80)
    notes: str = Field(default="", max_length=2000)


class Breakpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    condition: str = Field(min_length=1, max_length=950)
    seq: int = Field(ge=0, le=2**31)
    reverse: bool = False


def create_app(port: int, key: str) -> FastAPI:
    if os.environ.get("PYFORIX_PROFILE", "local") != "local":
        raise RuntimeError("Only the static demo build may be used for public viewing")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    api = APIRouter(prefix="/api/v1")
    host = f"127.0.0.1:{port}"
    cookie = secrets.token_urlsafe(32)
    ticket = key

    @app.middleware("http")
    async def protect(
        req: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if req.headers.getlist("host") != [host] or req.headers.getlist("origin") not in (
            [],
            ["http://" + host],
        ):
            return error(403, "Untrusted origin")
        if req.url.path.startswith("/api/"):
            if req.method != "GET" and (
                req.headers.get("origin") != "http://" + host
                or req.headers.getlist("x-pyforix") != ["1"]
            ):
                return error(403, "Invalid request origin")
            if req.url.path != "/api/v1/bootstrap" and not secrets.compare_digest(
                req.cookies.get("pyforix", "").encode(), cookie.encode()
            ):
                return error(401, "Authentication required")
            if (
                "transfer-encoding" in req.headers
                or len(req.headers.getlist("content-length")) > 1
                or not req.headers.get("content-length", "0").isascii()
                or not req.headers.get("content-length", "0").isdigit()
                or len(req.headers.get("content-length", "0")) > 9
                or int(req.headers.get("content-length", "0")) > MAX_BYTES
            ):
                return error(413, "Body too large")
        try:
            res = await call_next(req)
        except StateUnavailable:
            return error(409, "State unavailable")
        except (OSError, sqlite3.Error):
            return error(404, "Recording unavailable")
        except (ValueError, OverflowError):
            return error(422, "Invalid recording or request")
        res.headers["Cache-Control"] = "no-store"
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; img-src 'self' data:"
        )
        return res

    @app.exception_handler(HTTPException)
    async def http_error(req: Request, exc: HTTPException) -> Response:
        return error(exc.status_code, "Request refused")

    @app.exception_handler(RequestValidationError)
    async def invalid(req: Request, exc: RequestValidationError) -> Response:
        return error(422, "Invalid input")

    @api.post("/bootstrap")
    async def auth(req: Request) -> Response:
        nonlocal ticket
        tickets = req.headers.getlist("x-ticket")
        if (
            not ticket
            or len(tickets) != 1
            or not secrets.compare_digest(tickets[0].encode(), ticket.encode())
        ):
            return error(403, "Invalid launch ticket")
        ticket = ""
        res = Response(status_code=204)
        res.set_cookie("pyforix", cookie, httponly=True, samesite="strict", path="/api/v1")
        return res

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"version": __version__}

    @api.get("/sessions")
    def listing(
        cursor: Cursor = 0,
        limit: Limit = 100,
        status: str | None = None,
        search: Annotated[str, Query(max_length=256)] = "",
    ) -> dict[str, Any]:
        rows = search_sessions(search, status)
        return page(rows[cursor : cursor + limit + 1], cursor, limit)

    @api.get("/issues")
    def issues(cursor: Cursor = 0, limit: Limit = 100) -> dict[str, Any]:
        from pyforix.analysis.investigate import groups

        rows = groups(search_sessions())
        return page(
            [
                {**row, "count": len(row["sessions"]), "sessions": row["sessions"][:20]}
                for row in rows[cursor : cursor + limit + 1]
            ],
            cursor,
            limit,
        )

    @api.get("/sessions/{sid}/origins")
    def origins(
        sid: UUID,
        frame: Annotated[str, Query(max_length=128)],
        name: Annotated[str, Query(max_length=256)],
        seq: Cursor,
    ) -> list[dict[str, Any]]:
        from pyforix.analysis.investigate import lineage

        return lineage(folder_for(sid), frame, name, seq)

    @api.post("/sessions/{sid}/breakpoint")
    def breakpoint_hit(sid: UUID, body: Breakpoint) -> dict[str, Any]:
        from pyforix.query.executor import query_page

        return query_page(
            folder_for(sid),
            "FIND EVENTS WHERE " + body.condition,
            pivot=body.seq,
            reverse=body.reverse,
        )

    @api.get("/sessions/{sid}")
    def session(sid: UUID) -> dict[str, Any]:
        folder = folder_for(sid)
        info = summary(folder)
        with reader(folder) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='experiment'").fetchone():
                trial = db.execute(
                    "SELECT summary FROM experiment WHERE length(summary)<=100000 LIMIT 1"
                ).fetchone()
                if trial:
                    info["experiment"] = json.loads(trial[0])
            info["source_files"] = [
                dict(r)
                for r in db.execute("""
                SELECT e.source_id,s.relative_path,min(e.seq) AS seq FROM events e
                JOIN sources s ON e.source_id=s.id WHERE e.frame_id IS NOT NULL
                GROUP BY e.source_id ORDER BY seq LIMIT 100""")
            ]
            info["duration_ns"] = db.execute("SELECT max(elapsed_ns) FROM events").fetchone()[0]
            info["source_count"], info["saved_sources"] = db.execute(
                "SELECT count(*),count(content_text) FROM sources"
            ).fetchone()
            info["observations"], info["last_observation_seq"] = db.execute(
                "SELECT count(*), max(seq) FROM events WHERE frame_id IS NOT NULL"
            ).fetchone()
        return info

    @api.patch("/sessions/{sid}")
    def edit(sid: UUID, body: Annotation) -> dict[str, Any]:
        annotate(sid, body.display_name, body.notes)
        return summary(folder_for(sid))

    @api.delete("/sessions/{sid}")
    def remove(sid: UUID, confirm: bool = False) -> dict[str, bool]:
        if not confirm:
            raise HTTPException(409, "Confirmation required")
        delete(sid)
        return {"deleted": True}

    @api.get("/sessions/{sid}/state")
    def state(sid: UUID, seq: Annotated[int, Query(ge=1)]) -> dict[str, Any]:
        return Replay(folder_for(sid)).at(seq)

    @api.get("/sessions/{sid}/events")
    def events(
        sid: UUID,
        cursor: Cursor = 0,
        limit: Limit = 100,
        from_seq: Annotated[int, Query(ge=1, le=2**31)] | None = None,
        frame_id: str | None = None,
        event_type: str | None = None,
        source_id: int | None = None,
        line: int | None = None,
        thread_id: str | None = None,
        task_id: str | None = None,
        test: str | None = None,
    ) -> dict[str, Any]:
        params: list[int | str] = []
        clauses = []
        # Timeline seeks can start at the primary key instead of joining and
        # skipping every earlier event. The cursor stays relative to the filter.
        if from_seq is not None:
            clauses.append("e.seq>=?")
            params.append(from_seq)
        for field, value in (
            ("frame_id", frame_id),
            ("event_type", event_type),
            ("source_id", source_id),
            ("line", line),
            ("thread_id", thread_id),
        ):
            if value is not None:
                clauses.append("e." + field + "=?")
                params.append(value)
        if task_id is not None:
            clauses.append("f.task_id=?")
            params.append(task_id)
        if test is not None:
            clauses.append(
                "EXISTS(SELECT 1 FROM tests t WHERE t.node_id=? AND e.seq BETWEEN t.start_seq AND t.end_seq)"
            )
            params.append(test)
        sql = """SELECT e.*,f.function_name,s.relative_path,x.type_name,c.seq IS NOT NULL AS checkpoint FROM events e
            LEFT JOIN checkpoints c ON c.seq=e.seq
            LEFT JOIN frames f ON f.id=e.frame_id LEFT JOIN sources s ON s.id=e.source_id
            LEFT JOIN exceptions x ON x.seq=e.seq"""
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with reader(folder_for(sid)) as db:
            return page(
                [
                    dict(r)
                    for r in db.execute(
                        sql + " ORDER BY e.seq LIMIT ? OFFSET ?", [*params, limit + 1, cursor]
                    )
                ],
                cursor,
                limit,
            )

    @api.get("/sessions/{sid}/events/{seq}")
    def event(sid: UUID, seq: int) -> dict[str, Any]:
        with reader(folder_for(sid)) as db:
            row = db.execute("SELECT * FROM events WHERE seq=?", (seq,)).fetchone()
            if not row:
                raise HTTPException(404, "Unknown event")
            return dict(row)

    @api.get("/sessions/{sid}/variables")
    def variables(
        sid: UUID,
        cursor: Cursor = 0,
        limit: Limit = 100,
        search: Annotated[str, Query(max_length=256)] = "",
    ) -> dict[str, Any]:
        with reader(folder_for(sid)) as db:
            return page(
                [
                    dict(r)
                    for r in db.execute(
                        "SELECT DISTINCT frame_id,variable_name FROM variable_changes WHERE instr(variable_name,?)>0 ORDER BY frame_id,variable_name LIMIT ? OFFSET ?",
                        (search, limit + 1, cursor),
                    )
                ],
                cursor,
                limit,
            )

    @api.get("/sessions/{sid}/variables/history")
    def history(
        sid: UUID,
        frame_id: str,
        name: str,
        cursor: Cursor = 0,
        limit: Limit = 100,
        from_seq: Cursor = 0,
        to_seq: Cursor = 2**31,
    ) -> dict[str, Any]:
        with reader(folder_for(sid)) as db:
            return page(
                [
                    dict(r)
                    for r in db.execute(
                        "SELECT * FROM variable_changes WHERE frame_id=? AND variable_name=? AND seq BETWEEN ? AND ? ORDER BY seq LIMIT ? OFFSET ?",
                        (frame_id, name, from_seq, to_seq, limit + 1, cursor),
                    )
                ],
                cursor,
                limit,
            )

    @api.get("/sessions/{sid}/sources/{source_id}")
    def source(sid: UUID, source_id: int) -> dict[str, Any]:
        with reader(folder_for(sid)) as db:
            row = db.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
            if not row:
                raise HTTPException(404, "Unknown source")
            return dict(row)

    @api.get("/sessions/{sid}/exceptions")
    def exceptions(sid: UUID, cursor: Cursor = 0, limit: Limit = 100) -> dict[str, Any]:
        with reader(folder_for(sid)) as db:
            return page(
                [
                    dict(r)
                    for r in db.execute(
                        "SELECT * FROM exceptions ORDER BY seq LIMIT ? OFFSET ?",
                        (limit + 1, cursor),
                    )
                ],
                cursor,
                limit,
            )

    @api.get("/sessions/{sid}/export")
    def export(sid: UUID) -> Response:
        return Response(
            export_json(folder_for(sid)),
            media_type="application/json",
            headers={"Content-Disposition": "attachment; filename=recording.json"},
        )

    @api.post("/imports")
    async def upload(req: Request) -> dict[str, str]:
        from starlette.concurrency import run_in_threadpool

        return {"id": await run_in_threadpool(import_json, await req.body())}

    @api.get("/sessions/{sid}/tests")
    def test_outcomes(sid: UUID) -> list[dict[str, Any]]:
        from pyforix.analysis.comparison import tests

        with reader(folder_for(sid)) as db:
            return tests(db)

    @api.post("/sessions/{sid}/analyze")
    @api.get("/sessions/{sid}/findings")
    def findings(sid: UUID) -> list[dict[str, Any]]:
        from pyforix.analysis.exceptions import analyze

        return analyze(folder_for(sid))

    @api.post("/compare")
    def comparison(baseline: UUID, candidate: UUID, test: str | None = None) -> dict[str, Any]:
        from pyforix.analysis.comparison import compare

        return compare(folder_for(baseline), folder_for(candidate), test=test)

    @api.get("/sessions/{sid}/call-graph")
    def graph(sid: UUID, max_nodes: Limit = 1000) -> dict[str, Any]:
        result = metric_report(sid)
        if len(result["nodes"]) > max_nodes:
            result["truncated"] = True
            result["nodes"] = result["nodes"][:max_nodes]
            keys = {n["function"] for n in result["nodes"]}
            result["frames"] = [
                f
                for f in result["frames"]
                if f["relative_path"] + "::" + f["function_name"] in keys
            ]
            result["edges"] = [
                e for e in result["edges"] if e["caller"] in keys and e["callee"] in keys
            ]
        return {k: result[k] for k in ("nodes", "edges", "frames", "warning", "truncated")}

    @api.get("/sessions/{sid}/memory")
    def memory(sid: UUID, from_seq: Cursor = 0, to_seq: Cursor = 2**31) -> dict[str, Any]:
        from pyforix.analysis.profiling import metrics

        result = metrics(folder_for(sid), from_seq, to_seq)
        return {
            k: result[k]
            for k in ("samples", "peaks", "trends", "allocation_sites", "gc", "warning")
        }

    @api.get("/sessions/{sid}/threads")
    def threads(
        sid: UUID, thread_id: str | None = None, task_id: str | None = None
    ) -> dict[str, Any]:
        result = metric_report(sid)
        result["frames"] = [
            f
            for f in result["frames"]
            if (not thread_id or f["thread_id"] == thread_id)
            and (not task_id or f.get("task_id") == task_id)
        ]
        ids = {f["id"] for f in result["frames"]}
        result["lanes"] = {
            lane: frames for lane, frames in result["lanes"].items() if frames[0] in ids
        }
        return {k: result[k] for k in ("lanes", "frames", "truncated")}

    @api.get("/sessions/{sid}/metrics")
    def metric_report(sid: UUID) -> dict[str, Any]:
        from pyforix.analysis.profiling import metrics

        return metrics(folder_for(sid))

    @api.post("/sessions/{sid}/query", response_model=None)
    def search(sid: UUID, body: Search) -> dict[str, Any] | Response:
        from pyforix.query.executor import QueryError, query_page

        try:
            return query_page(folder_for(sid), body.expression, body.cursor)
        except QueryError as exc:
            return error(422, str(exc))

    app.include_router(api)
    if STATIC.is_dir():

        @app.get("/sessions")
        @app.get("/sessions/{sid}")
        @app.get("/sessions/{sid}/{view}")
        @app.get("/docs")
        @app.get("/settings")
        @app.get("/compare")
        def local_screen(sid: UUID | None = None, view: str | None = None) -> FileResponse:
            if view and view not in (
                "explorer",
                "variables",
                "tests",
                "exceptions",
                "memory",
                "query",
                "concurrency",
                "invariants",
                "flaky",
                "call-graph",
            ):
                raise HTTPException(404)
            return FileResponse(STATIC / "index.html")

        app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app
