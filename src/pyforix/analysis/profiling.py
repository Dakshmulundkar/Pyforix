"""Read observed frame intervals and opt-in process samples."""

import gc
import itertools
import sqlite3
import tracemalloc
from pathlib import Path
from typing import Any

from pyforix.storage.database import reader

type Site = tuple[str, int, int, int]
type Summary = tuple[str, int, int, int]


def gc_counts() -> tuple[int, int, int]:
    stats = gc.get_stats()
    return (
        sum(g["collections"] for g in stats),
        sum(g["collected"] for g in stats),
        sum(g["uncollectable"] for g in stats),
    )


def snapshot() -> tracemalloc.Snapshot | None:
    if not tracemalloc.is_tracing() or tracemalloc.get_tracemalloc_memory() > 8 * 1024 * 1024:
        return None
    return tracemalloc.take_snapshot()


class Sampler:
    def __init__(self) -> None:
        try:
            from psutil import Process
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                'Memory profiling requires python -m pip install "pyforix[profiling]"'
            ) from exc

        self.process = Process()
        self.owns = not tracemalloc.is_tracing()
        if self.owns:
            tracemalloc.start()
        self.paths: dict[str, str] = {}
        self.initial_gc = gc_counts()
        try:
            self.before = snapshot()
        except (MemoryError, RuntimeError):
            self.before = None

    def sample(self) -> tuple[int | None, int, int]:
        current, peak = tracemalloc.get_traced_memory()
        try:
            rss = self.process.memory_info().rss
        except OSError:
            rss = None
        return rss, current, peak

    def close(self) -> tuple[Summary, list[Site]]:
        sites: list[Site] = []
        status = "unavailable"
        a, b, c = gc_counts()
        x, y, z = self.initial_gc
        try:
            after = snapshot()
            if self.before is not None and after is not None:
                status = "sampled"
                for stat in after.compare_to(self.before, "lineno"):
                    frame = stat.traceback[0]
                    if frame.filename in self.paths and stat.size_diff > 0:
                        sites.append(
                            (
                                self.paths[frame.filename],
                                frame.lineno,
                                stat.size_diff,
                                stat.count_diff,
                            )
                        )
                        if len(sites) >= 25:
                            break
        except (RuntimeError, MemoryError):
            status = "unavailable"
            sites.clear()
        finally:
            self.before = None
            self.paths.clear()
            if self.owns and tracemalloc.is_tracing():
                tracemalloc.stop()
        return (status, a - x, b - y, c - z), sites


def trend(points: list[tuple[int, int]]) -> dict[str, Any]:
    start, end = points[0], points[-1]
    # Equal observations after growth are consistent with a cache warming up.
    tail = [value for _, value in points[-max(3, len(points) // 2) :]]
    return {
        "sample_count": len(points),
        "delta_bytes": end[1] - start[1],
        "bytes_per_event": (end[1] - start[1]) / (end[0] - start[0]),
        "sustained_growth": all(y[1] > x[1] for x, y in itertools.pairwise(points)),
        "flat_tail": min(tail) == max(tail),
    }


def peaks(db: sqlite3.Connection, start: int = 0, stop: int = 2**31) -> dict[str, Any]:
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_samples'").fetchone():
        return {}
    row = db.execute(
        """SELECT max(rss_bytes),max(python_peak_bytes) FROM memory_samples
        WHERE seq BETWEEN ? AND ?""",
        (start, stop),
    ).fetchone()
    return {"sampled_rss_bytes": row[0], "python_peak_bytes": row[1]} if row[1] is not None else {}


def cross_lane_changes(
    db: sqlite3.Connection, frames: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Compare observed globals in overlapping frames, without inferring writers."""
    by_id = {f["id"]: f for f in frames}
    if len({(f["thread_id"], f.get("task_id")) for f in frames}) < 2:
        return []
    prior: dict[tuple[int, str], tuple[str, int, int]] = {}
    hits = []
    for row in db.execute("""
        SELECT e.source_id,v.variable_name,v.seq,v.frame_id FROM variable_changes v
        JOIN events e USING(seq)
        WHERE v.variable_name GLOB 'global:*' AND v.operation='update'
        AND v.value_status='known' ORDER BY v.seq LIMIT 10000"""):
        frame = by_id.get(row[3])
        if not frame or frame["exited_seq"] is None:
            continue
        key = (row[0], row[1])
        lane = frame["thread_id"] + "/" + (frame.get("task_id") or "sync")
        last = prior.get(key)
        if last and last[0] != lane and last[2] >= frame["entered_seq"]:
            hits.append(
                {
                    "name": row[1],
                    "before": last[1],
                    "after": row[2],
                    "first_lane": last[0],
                    "second_lane": lane,
                }
            )
            if len(hits) == 50:
                break
        prior[key] = lane, row[2], frame["exited_seq"]
    return hits


def metrics(folder: Path, from_seq: int = 0, to_seq: int = 2**31) -> dict[str, Any]:
    with reader(folder) as db:
        frames = [
            dict(row)
            for row in db.execute("""SELECT f.id,f.parent_id,f.function_name,f.entered_seq,f.exited_seq,
            s.relative_path,f.thread_id,(SELECT count(*) FROM events x WHERE x.frame_id=f.id AND x.event_type='EXCEPTION') AS exceptions,CASE WHEN e.capture_status!='unsupported_suspension'
            THEN r.elapsed_ns-e.elapsed_ns END AS inclusive_ns
            FROM frames f JOIN events e ON e.seq=f.entered_seq LEFT JOIN events r ON r.seq=f.exited_seq
            JOIN sources s ON s.id=f.source_id ORDER BY f.entered_seq LIMIT 1001""")
        ]
        if db.execute("SELECT max(version) FROM schema_meta").fetchone()[0] >= 3:
            tasks = {
                r[0]: r[1]
                for r in db.execute("SELECT id,task_id FROM frames ORDER BY entered_seq LIMIT 1001")
            }
            for f in frames:
                f["task_id"] = tasks.get(f["id"])
        uncertain = (
            bool(db.execute("SELECT gap_count FROM sessions").fetchone()[0]) or len(frames) > 1000
        )
        incomplete = {f["parent_id"] for f in frames if f["inclusive_ns"] is None}
        children: dict[str, int] = {}
        for f in frames:
            if f["parent_id"]:
                parent = f["parent_id"]
                children[parent] = children.get(parent, 0) + (f["inclusive_ns"] or 0)
        for f in frames:
            f["exclusive_ns"] = (
                f["inclusive_ns"] - children.get(f["id"], 0)
                if f["inclusive_ns"] is not None
                and not uncertain
                and f["id"] not in incomplete
                and f["inclusive_ns"] >= children.get(f["id"], 0)
                else None
            )
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        allocation_sites = (
            [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM allocation_sites ORDER BY net_bytes DESC LIMIT 25"
                )
            ]
            if "allocation_sites" in tables
            else []
        )
        overview = (
            db.execute("SELECT * FROM memory_summary").fetchone()
            if "memory_summary" in tables
            else None
        )
        shared = cross_lane_changes(db, frames[:1000])
        maxima = peaks(db, from_seq, to_seq)
        samples = (
            [
                dict(r)
                for r in db.execute(
                    """WITH ordered AS (
                SELECT *,row_number() OVER(ORDER BY seq) AS rn,count(*) OVER() AS total FROM memory_samples WHERE seq BETWEEN ? AND ?
            ) SELECT seq,rss_bytes,python_current_bytes,python_peak_bytes FROM ordered
            WHERE rn=total OR (rn-1)%max(1,(total+998)/999)=0 ORDER BY seq LIMIT 1000""",
                    (from_seq, to_seq),
                )
            ]
            if "memory_samples" in tables
            else []
        )
        findings = (
            [dict(r) for r in db.execute("SELECT * FROM findings ORDER BY id LIMIT 1000")]
            if "findings" in tables
            else []
        )
    nodes: dict[str, dict[str, Any]] = {}
    edges: dict[tuple[str, str], int] = {}
    labels: dict[str, str] = {}
    lanes: dict[str, list[str]] = {}
    for f in frames[:1000]:
        label = f["relative_path"] + "::" + f["function_name"]
        labels[f["id"]] = label
        node = nodes.setdefault(
            label,
            {"function": label, "calls": 0, "timed_calls": 0, "inclusive_ns": 0, "exceptions": 0},
        )
        node["calls"] += 1
        node["exceptions"] += f["exceptions"]
        if f["inclusive_ns"] is not None:
            node["timed_calls"] += 1
            node["inclusive_ns"] += f["inclusive_ns"]
        if f["parent_id"] in labels:
            edge = (labels[f["parent_id"]], label)
            edges[edge] = edges.get(edge, 0) + 1
        lane = f["thread_id"] + "/" + (f.get("task_id") or "sync")
        lanes.setdefault(lane, []).append(f["id"])
    trends = {}
    for key in ("rss_bytes", "python_current_bytes"):
        points = [(sample["seq"], sample[key]) for sample in samples if sample[key] is not None]
        if len(points) >= 4:
            trends[key] = trend(points)
    return {
        "peaks": maxima,
        "lanes": lanes,
        "shared_observations": shared,
        "allocation_sites": allocation_sites,
        "gc": dict(overview) if overview else None,
        "trends": trends,
        "nodes": list(nodes.values()),
        "edges": [{"caller": k[0], "callee": k[1], "calls": count} for k, count in edges.items()],
        "frames": frames[:1000],
        "truncated": len(frames) > 1000,
        "samples": samples,
        "findings": findings,
        "warning": "Observed wall times include tracing. RSS and Python allocations include recorder overhead.",
    }
