import { Project } from "./Project";
import { usePreferences, Trail, Watches } from "./Trail";
import React, { useState, useRef, useEffect, Suspense, lazy } from "react";
import { Breakpoint, Issues } from "./Investigate";
import { createRoot } from "react-dom/client";
import {
  QueryClientProvider,
  QueryClient,
  useQuery,
} from "@tanstack/react-query";
import { useVirtualizer } from "@tanstack/react-virtual";
import { create } from "zustand";
import {
  Activity,
  Archive,
  BookOpen,
  SlidersHorizontal,
  Clock3,
  FileCode2,
  Search,
  X,
  ListTree,
  GitCompare,
  Bug,
  Waypoints,
  Network,
  ChartLine,
  SquareTerminal,
  Braces,
  FlaskConical,
  ShieldCheck,
  LayoutDashboard,
  History,
  CircleAlert,
  CircleCheck,
  PencilLine,
  RefreshCw,
  ChevronsLeft,
  ChevronsRight,
  Bookmark,
  Keyboard,
  AlertTriangle,
  FolderOpen,
  PanelLeft,
  Maximize2,
  Minimize2,
  ChevronLeft,
  ChevronRight,
  Play,
  Pause,
  Upload,
  ArrowDownToLine,
  Trash2,
} from "lucide-react";
import {
  request,
  api,
  bounded,
  changed,
  Session,
  Row,
  Snapshot,
  Page,
} from "./data";
import "./style.css";
import { Variables, Overview, Guidance } from "./Pages";
function locationState() {
  const path = location.pathname.split("/");
  const params = new URLSearchParams(location.search);
  const viewed = path[1] === "compare" ? "compare" : path[3] || "overview";
  const candidate =
    path[1] === "compare"
      ? params.get("candidate")
      : path[1] === "sessions"
        ? path[2]
        : "";
  const initialId =
    candidate && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(candidate)
      ? candidate
      : "";
  const initialSeq = bounded(Number(params.get("seq")) || 1, 1000001);
  return {
    id: initialId,
    seq: initialSeq,
    view: initialId ? viewed : "explorer",
  };
}
const address = (id: string, view: string, n: number) =>
  view === "compare"
    ? "/compare?candidate=" + id + "&seq=" + n
    : "/sessions/" + id + (view === "overview" ? "" : "/" + view) + "?seq=" + n;
const loadSource = () => import("./Source");
const Source = lazy(loadSource);
const client = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 30000, gcTime: 60000 },
  },
});
const useSelection = create<{
  view: string;
  navigate: (view: string) => void;
  id: string;
  seq: number;
  select: (id: string, seq: number) => void;
}>((set, get) => ({
  ...locationState(),
  navigate: (view) => {
    const { id, seq } = get();
    history.pushState(null, "", address(id, view, seq));
    set({ view });
    window.scrollTo(0, 0);
  },
  select: (id, seq) => {
    const different = get().id !== id;
    const view = different ? "explorer" : get().view;
    const url = id ? address(id, view, seq) : "/sessions";
    if (different) {
      history.pushState(null, "", url);
      window.scrollTo(0, 0);
    } else history.replaceState(null, "", url);
    set({ id, seq, view });
  },
}));
window.addEventListener("popstate", () =>
  useSelection.setState(locationState()),
);
const tools = [
  ["overview", LayoutDashboard],
  ["explorer", History],
  ["variables", Braces],
  ["exceptions", Bug],
  ["compare", GitCompare],
  ["query", SquareTerminal],
  ["call-graph", ListTree],
  ["memory", ChartLine],
  ["concurrency", Network],
  ["tests", FlaskConical],
  ["flaky", Waypoints],
  ["invariants", ShieldCheck],
] as const;
function Finder({
  session,
  pins,
  inspect,
  onClose,
}: {
  session: Session;
  pins: number[];
  inspect: (n: number) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const navigate = useSelection((s) => s.navigate);
  const [term, set] = useState("");
  const [index, focus] = useState(0);
  const text = term.trim().toLowerCase();
  const n = Number(text.replace(/^#/, ""));
  const options = [
    ...(Number.isInteger(n) &&
    n > (session.discarded_events || 0) &&
    n <= (session.last_observation_seq ?? session.last_committed_seq)
      ? [{ name: "Jump to #" + n, tag: "Event", run: () => inspect(n) }]
      : []),
    ...pins.map((p) => ({
      name: "Bookmark #" + p,
      tag: "Saved",
      run: () => inspect(p),
    })),
    ...tools.map(([v]) => ({
      name: v.replace("-", " "),
      tag: "View",
      run: () => navigate(v),
    })),
    ...(session.source_files || []).map((f) => ({
      name: f.relative_path,
      tag: "#" + f.seq,
      run: () => inspect(f.seq),
    })),
  ].filter((o) => o.name.toLowerCase().includes(text));
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  useEffect(() => {
    dialog.current
      ?.querySelector("[aria-selected=true]")
      ?.scrollIntoView({ block: "nearest" });
  }, [index, term]);
  function choose(i: number) {
    if (!options[i]) return;
    dialog.current?.close();
    options[i].run();
  }
  return (
    <dialog
      ref={dialog}
      aria-label="Quick jump"
      className="finder"
      onClose={onClose}
    >
      <div>
        <Search />
        <input
          autoFocus
          role="combobox"
          aria-controls="matches"
          aria-label="Search views, files and events"
          aria-expanded="true"
          aria-activedescendant={options.length ? "match" + index : undefined}
          placeholder="View, file, bookmark or event number…"
          value={term}
          onChange={(e) => {
            set(e.target.value);
            focus(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.nativeEvent.isComposing) {
              e.preventDefault();
              choose(index);
            }
            if (
              options.length &&
              (e.key === "ArrowDown" || e.key === "ArrowUp")
            ) {
              e.preventDefault();
              focus(
                (index + (e.key === "ArrowUp" ? -1 : 1) + options.length) %
                  options.length,
              );
            }
          }}
        />
        <button
          aria-label="Close search"
          onClick={() => dialog.current?.close()}
        >
          <X />
        </button>
      </div>
      <div id="matches" role="listbox" aria-label="Matches">
        {options.map((o, i) => (
          <button
            role="option"
            tabIndex={-1}
            key={i}
            id={"match" + i}
            aria-selected={i === index}
            onClick={() => choose(i)}
          >
            {o.name}
            <small>{o.tag}</small>
          </button>
        ))}
      </div>
      {!options.length && (
        <p>
          No match. Enter an event from {(session.discarded_events || 0) + 1} to{" "}
          {session.last_observation_seq ?? session.last_committed_seq}.
        </p>
      )}
    </dialog>
  );
}
function Sidebar({ compact }: { compact: boolean }) {
  const { view, id, seq, navigate } = useSelection();
  return (
    <nav
      className={"views" + (compact ? " compact" : "")}
      aria-label="Recording views"
    >
      {tools.map(([v, Icon], i) => (
        <React.Fragment key={v}>
          {(i === 4 || i === 9) && <hr />}
          <a
            title={v.replace("-", " ")}
            aria-label={v.replace("-", " ")}
            href={address(id, v, seq)}
            aria-current={v === view ? "page" : undefined}
            onClick={(e) => {
              if (!e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
                e.preventDefault();
                navigate(v);
              }
            }}
          >
            <Icon />
            <span>{v.replace("-", " ")}</span>
          </a>
        </React.Fragment>
      ))}
    </nav>
  );
}
function dataQuery<T>(path: string) {
  return {
    queryKey: [path],
    queryFn: ({ signal }: { signal: AbortSignal }) =>
      request<T>(path, { signal }),
  };
}
function useData<T>(path: string) {
  return useQuery({ ...dataQuery<T>(path), enabled: !!path });
}
function Notice({ message }: { message?: string }) {
  return (
    <p className="notice" role="status">
      {message || "Loading observations…"}
    </p>
  );
}
function Library() {
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const [status, show] = useState("");
  const [sort, order] = useState("Newest");
  const [editing, edit] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const [term, search] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => {
      setOffset(0);
      search(filter.trim());
    }, 180);
    return () => clearTimeout(timer);
  }, [filter]);
  const list = useData<Page<Session>>(
    "/sessions?cursor=" +
      offset +
      "&search=" +
      encodeURIComponent(term) +
      "&status=" +
      status,
  );
  const { select } = useSelection();
  const rows = list.data?.items || [];
  const visible = [...rows];
  if (sort === "Oldest") visible.reverse();
  if (sort === "Most events") visible.sort((a, b) => size(b) - size(a));
  function size(s: Session) {
    return s.last_committed_seq - (s.discarded_events || 0);
  }
  async function modify(path: string, method: string, body?: File | string) {
    try {
      await request(path, {
        method,
        body,
        headers:
          typeof body === "string"
            ? { "Content-Type": "application/json" }
            : {},
      });
      edit(null);
      client.clear();
      setOffset(0);
      await list.refetch();
      setError("");
    } catch (e) {
      setError(String(e));
    }
  }
  return (
    <div className="library">
      <div className="titleRow">
        <div>
          <small className="overline">Trace library</small>
          <h1>Recordings</h1>
        </div>
        <input
          ref={file}
          hidden
          type="file"
          accept=".json,.pyforix"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) void modify("/imports", "POST", f);
            e.target.value = "";
          }}
        />
        <button className="primary" onClick={() => file.current?.click()}>
          <Upload /> Import recording
        </button>
      </div>
      <Project intro />
      <div className="insights">
        <div>
          <Archive />{" "}
          <div>
            <span>Recordings on page</span>
            <strong>{rows.length}</strong>
          </div>
        </div>
        <div>
          <CircleAlert className="failed" />
          <div>
            <span>Failed runs</span>
            <strong>{rows.filter((r) => r.status === "failed").length}</strong>
          </div>
        </div>
        <div>
          <Activity />
          <div>
            <span>Retained events</span>
            <strong>
              {rows.reduce((n, r) => n + size(r), 0).toLocaleString()}
            </strong>
          </div>
        </div>
        <div
          className="pulse"
          title="Event counts by recording, oldest to newest"
        >
          {[...rows].reverse().map((s) => (
            <i
              key={s.id}
              className={s.status}
              title={s.id.slice(0, 8) + " · " + size(s) + " events"}
              style={{
                height:
                  Math.max(
                    4,
                    (100 * Math.log2(size(s) + 1)) /
                      Math.log2(Math.max(1, ...rows.map(size)) + 1),
                  ) + "%",
              }}
            />
          ))}
        </div>
      </div>
      {error && <Notice message={error} />}
      <div className="toolbar">
        <label className="search">
          <Search />
          <input
            aria-label="Search displayed sessions"
            placeholder="Search all runs, releases, errors or trace IDs"
            maxLength={256}
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          {filter && (
            <button aria-label="Clear search" onClick={() => setFilter("")}>
              <X />
            </button>
          )}
        </label>
        <select
          aria-label="Filter page by status"
          value={status}
          onChange={(e) => {
            setOffset(0);
            show(e.target.value);
          }}
        >
          <option value="">All statuses</option>
          {["completed", "failed", "limited", "recording", "interrupted"].map(
            (x) => (
              <option key={x}>{x}</option>
            ),
          )}
        </select>
        <select
          aria-label="Sort this page"
          value={sort}
          onChange={(e) => order(e.target.value)}
        >
          {["Newest", "Oldest", "Most events"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
        <button
          aria-label="Refresh recordings"
          title="Refresh recordings"
          onClick={() => list.refetch()}
        >
          <RefreshCw />
        </button>
      </div>
      <Issues
        choose={(term) => {
          show("");
          setFilter(term);
        }}
      />
      {editing && (
        <form
          className="edit"
          onSubmit={(e) => {
            e.preventDefault();
            void modify(
              "/sessions/" + editing.id,
              "PATCH",
              JSON.stringify({
                display_name: editing.display_name || "",
                notes: editing.notes || "",
              }),
            );
          }}
        >
          <input
            placeholder="Display name"
            aria-label="Display name"
            maxLength={80}
            value={editing.display_name || ""}
            onChange={(e) => edit({ ...editing, display_name: e.target.value })}
          />
          <input
            placeholder="Private notes"
            aria-label="Private notes"
            maxLength={2000}
            value={editing.notes || ""}
            onChange={(e) => edit({ ...editing, notes: e.target.value })}
          />
          <button>Save</button>
          <button type="button" onClick={() => edit(null)}>
            Cancel
          </button>
        </form>
      )}
      {!list.data ? (
        <Notice message={list.error?.message} />
      ) : !list.data.items.length && !term && !status && !offset ? (
        <section>
          <h2>No recordings yet</h2>
          <code>pyforix record path/to/script.py</code>
        </section>
      ) : !visible.length ? (
        <section className="empty">
          No recordings match these filters.{" "}
          <button
            onClick={() => {
              show("");
              setFilter("");
            }}
          >
            Reset filters
          </button>
        </section>
      ) : (
        <div className="index">
          <div className="columns">
            <span>Recording</span>
            <span>Outcome</span>
            <span>Recorded</span>
            <span>Events</span>
            <span>Runtime</span>
          </div>
          {visible.map((s) => (
            <section key={s.id} className="row">
              <button
                className="session"
                onClick={() => select(s.id, (s.discarded_events || 0) + 1)}
              >
                <span className="identity">
                  <FileCode2 />
                  <span>
                    <strong>
                      {s.display_name ||
                        s.first_source ||
                        s.target_display ||
                        "Recording"}
                    </strong>
                    <code>
                      {s.id.slice(0, 8)} · {s.mode}
                    </code>
                  </span>
                </span>
                <span className={"badge " + s.status}>
                  {s.status === "failed" ? (
                    <CircleAlert />
                  ) : s.status === "completed" ? (
                    <CircleCheck />
                  ) : (
                    <Clock3 />
                  )}
                  {s.status}
                </span>
                <span>
                  {new Date(s.created_at).toLocaleString(undefined, {
                    month: "short",
                    day: "numeric",
                    year: "numeric",
                    hour: "numeric",
                    minute: "2-digit",
                  })}
                </span>
                <span>{size(s)} events</span>
                <span>Python {s.python_version}</span>
              </button>
              <div className="actions">
                {s.status !== "recording" && (
                  <button
                    title="Edit"
                    aria-label="Edit"
                    onClick={() => edit(s)}
                  >
                    <PencilLine />
                  </button>
                )}
                {["failed", "completed"].includes(s.status) &&
                  !s.discarded_events &&
                  s.last_committed_seq <= 10001 && (
                    <a
                      aria-label="Export sanitized recording"
                      href={api + "/sessions/" + s.id + "/export"}
                    >
                      <ArrowDownToLine />
                    </a>
                  )}
                {s.status !== "recording" && (
                  <button
                    aria-label="Delete session"
                    onClick={() => {
                      if (confirm("Delete session " + s.id + "?"))
                        void modify(
                          "/sessions/" + s.id + "?confirm=true",
                          "DELETE",
                        );
                    }}
                  >
                    <Trash2 />
                  </button>
                )}
              </div>
            </section>
          ))}
        </div>
      )}
      <div className="controls">
        <p>
          <ShieldCheck /> Local only · Recorded values can contain sensitive
          data.
        </p>
        {(!!offset || list.data?.has_more) && (
          <>
            <button disabled={!offset} onClick={() => setOffset(offset - 100)}>
              Previous
            </button>
            <button
              disabled={!list.data?.has_more}
              onClick={() => setOffset(offset + 100)}
            >
              Next
            </button>
          </>
        )}
      </div>
    </div>
  );
}
function Timeline({
  base,
  max,
  jump,
  first,
  pins,
}: {
  pins: number[];
  max: number;
  first: number;
  base: string;
  jump: (n: number) => void;
}) {
  const { seq } = useSelection();
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(0);
  const cursor = filter
    ? page
    : Math.max(0, Math.floor((seq - first) / 250) * 250);
  const events = useData<Page<Row>>(
    base +
      "/events?limit=250&" +
      (filter
        ? "cursor=" + cursor + "&event_type=" + filter
        : "from_seq=" + (first + cursor)),
  );
  const rows = events.data?.items.filter((row) => row.seq <= max) || [];
  const ref = useRef<HTMLDivElement>(null);
  const v = useVirtualizer({
    count: rows.length,
    getScrollElement: () => ref.current,
    estimateSize: () => 34,
    overscan: 5,
  });
  useEffect(() => {
    if (events.data && !filter)
      v.scrollToIndex(seq - cursor - first, { align: "auto" });
  }, [events.data, seq]);
  return (
    <section className="timeline">
      <h2>
        <span>
          <Activity /> Timeline
        </span>
        <span className="legend">
          <b className="CALL">Call</b>
          <b className="LINE">Line</b>
          <b className="RETURN">Return</b>
          <b className="EXCEPTION">Exception</b>
        </span>
        {rows.length > 0 && (
          <code>
            #{rows[0].seq} – #{rows.at(-1)!.seq}
          </code>
        )}
        <select
          aria-label="Event filter"
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            setPage(0);
          }}
        >
          <option value="">All events</option>
          {["LINE", "CALL", "RETURN", "EXCEPTION", "GAP"].map((t) => (
            <option key={t}>{t}</option>
          ))}
        </select>
      </h2>
      <div className="ruler" aria-label="Events on this page">
        {rows.map((r) => (
          <button
            tabIndex={-1}
            aria-label={"Event " + r.seq + " " + r.event_type}
            key={r.seq}
            className={[
              r.event_type,
              r.seq === seq ? "here" : "",
              pins.includes(r.seq) ? "pinned" : "",
            ].join(" ")}
            title={
              "#" +
              r.seq +
              " · " +
              r.event_type +
              " · " +
              (r.type_name || r.function_name || "") +
              (r.line ? " L" + r.line : "") +
              (r.checkpoint ? " · Checkpoint" : "")
            }
            onClick={() => jump(r.seq)}
          >
            <i />
            {!!r.checkpoint && <em />}
          </button>
        ))}
      </div>
      {filter && (
        <div className="controls">
          <button disabled={!page} onClick={() => setPage(page - 250)}>
            Previous
          </button>
          <button
            disabled={!events.data?.has_more}
            onClick={() => setPage(page + 250)}
          >
            Next
          </button>
        </div>
      )}
      <div className="scroll" ref={ref}>
        {!rows.length && (
          <Notice
            message={
              events.error?.message ||
              (events.data ? "No matching events" : undefined)
            }
          />
        )}
        <div style={{ height: v.getTotalSize(), position: "relative" }}>
          {v.getVirtualItems().map((item) => {
            const r = rows[item.index];
            return (
              <button
                className={"event " + (r.seq === seq ? "selected" : "")}
                key={r.seq}
                onClick={() => jump(r.seq)}
                style={{ top: item.start }}
              >
                <code>
                  #{r.seq}
                  {r.checkpoint ? (
                    <span title="Checkpoint" aria-label="Checkpoint">
                      {" "}
                      ◆
                    </span>
                  ) : null}
                </code>
                <span>
                  <b className={r.event_type}>{r.event_type}</b>{" "}
                  {r.line ? "L" + r.line : ""}
                </span>
                <span>{r.type_name || r.function_name}</span>
                <span>{r.relative_path}</span>
                <code>{(r.elapsed_ns / 1e6).toFixed(3)} ms</code>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
function Details({
  local,
  files,
  first,
  failure,
  base,
  state,
  jump,
}: {
  base: string;
  first: number;
  failure?: string;
  files: Session["source_files"];
  local: ReturnType<typeof usePreferences>;
  state: Snapshot;
  jump: (n: number) => void;
}) {
  const [chosen, choose] = useState("");
  const [query, search] = useState("");
  const [only, restrict] = useState(false);
  const [name, setName] = useState("");
  const id = state.stack.includes(chosen) ? chosen : state.frame_id;
  const frame = state.frames[id];
  const lineage = useData<
    {
      seq: number;
      frame: string;
      name: string;
      basis: string;
      inputs: string[];
    }[]
  >(
    name
      ? base +
          "/origins?" +
          new URLSearchParams({ frame: id, name, seq: String(state.seq) })
      : "",
  );
  const prev = useData<Snapshot>(
    state.seq > first ? base + "/state?seq=" + (state.seq - 1) : "",
  );
  const source = useData<{
    relative_path: string;
    content_text: string;
    capture_status: string;
  }>(base + "/sources/" + frame.source_id);
  const history = useData<Page<{ seq: number; operation: string }>>(
    name
      ? base +
          "/variables/history?frame_id=" +
          id +
          "&name=" +
          encodeURIComponent(name)
      : "",
  );
  const before = prev.data?.frames[id];
  const values = Object.entries(frame.locals)
    .filter(([key]) => key.toLowerCase().includes(query.toLowerCase()))
    .map(([key, value]) => ({
      key,
      value,
      different: changed(before, frame, key),
    }))
    .filter((item) => !only || item.different);
  return (
    <>
      <section className="stackPanel">
        <h2>
          <FolderOpen /> Source files
        </h2>
        {files?.map((file) => (
          <button
            key={file.source_id}
            className={frame.source_id === file.source_id ? "activeFile" : ""}
            title={"First observation #" + file.seq}
            onClick={() => jump(file.seq)}
          >
            <FileCode2 />
            {file.relative_path}
          </button>
        ))}
        <h2>
          <ListTree /> Call stack <code>{state.stack.length}</code>
        </h2>
        <div className="stack">
          {state.stack.map((fid) => (
            <button
              key={fid}
              className={fid === id ? "selected" : ""}
              onClick={() => {
                choose(fid);
                setName("");
              }}
            >
              <span>{state.frames[fid].function}</span>
              <code>{fid}</code>
            </button>
          ))}
        </div>
      </section>
      <section className="codePane">
        <h2>
          <FileCode2 />
          {source.data?.relative_path || frame.function}
          {source.data?.content_text?.includes("# omitted") && (
            <small title="Comments, string literals and sensitive lines can be omitted from captured code.">
              Masked
            </small>
          )}
          <code>L{frame.line}</code>
        </h2>
        {source.data?.content_text ? (
          <Suspense fallback={<Notice />}>
            <Source
              exception={!!failure && id === state.frame_id}
              text={source.data.content_text}
              line={frame.line}
              previous={
                id === state.frame_id ? state.previous_observed_line : undefined
              }
            />
          </Suspense>
        ) : source.data ? (
          <div className="noSource">
            <small>Source · {source.data.capture_status}</small>
            <h3>
              {frame.function} · line {frame.line}
            </h3>
            <p>
              {base.split("/").pop()?.slice(0, 8)} ·{" "}
              {source.data.capture_status === "oversize"
                ? "File or masked view exceeds the capture limit. Try a smaller module (16 KiB maximum)."
                : source.data.capture_status === "unsupported"
                  ? "Use a UTF-8 Python file that can be tokenized."
                  : source.data.capture_status === "unavailable"
                    ? "Check file access and use a regular file under the selected root."
                    : "No code stored. Enable capture_source for a new run with reviewed code."}{" "}
              This recording remains unchanged.
            </p>
            {source.data.capture_status === "omitted" && (
              <pre>pyforix record --source {source.data.relative_path}</pre>
            )}
            <a href="/settings">
              Recording settings <ChevronRight />
            </a>
          </div>
        ) : (
          <Notice message={source.error?.message} />
        )}
      </section>
      <section className="bindingsPanel">
        <h2>
          <Braces /> Variables <small>{frame.quality}</small>
        </h2>
        {failure && (
          <div className="failure">
            <AlertTriangle /> {failure} · #{state.seq}
          </div>
        )}
        <Watches local={local} state={state} />
        <div className="varFilters">
          <input
            value={query}
            onChange={(e) => search(e.target.value)}
            placeholder="Filter locals"
            aria-label="Filter locals"
          />
          <button
            aria-pressed={only}
            title="Only show changes since the previous event"
            onClick={() => restrict(!only)}
          >
            Changed
          </button>
        </div>
        {!values.length && (
          <Notice
            message={
              !Object.keys(frame.locals).length
                ? "No locals observed"
                : only && !before
                  ? "No previous frame available"
                  : "No matching locals"
            }
          />
        )}
        {values.map(({ key: k, value: v, different }) => (
          <div key={k} className="variable">
            <button
              className={different ? "changed" : ""}
              aria-expanded={name === k}
              onClick={() => setName(name === k ? "" : k)}
            >
              {k}
            </button>
            <small>{v.type}</small>
            {different && before?.locals[k]?.value !== undefined && (
              <del title="Previous value">
                {JSON.stringify(before.locals[k].value)} →
              </del>
            )}
            <code>
              {v.value !== undefined ? JSON.stringify(v.value) : v.type}
            </code>
            {name === k && (
              <>
                <details>
                  <summary>Captured value</summary>
                  <pre>{JSON.stringify(v, null, 2)}</pre>
                </details>
                <Trail
                  key={id + k}
                  local={local}
                  base={base}
                  name={k}
                  frame={id}
                  seq={state.seq}
                  jump={jump}
                />
                {!!lineage.data?.length && <p>Possible origins</p>}
                {lineage.data?.map((n) => (
                  <button key={n.seq + n.name} onClick={() => jump(n.seq)}>
                    #{n.seq} {n.name}{" "}
                    {n.inputs.length ? "← " + n.inputs.join(", ") : ""} ·{" "}
                    {n.basis} · {n.frame}
                  </button>
                ))}
                {lineage.error && <Notice message={lineage.error.message} />}
                <p>Binding history</p>
                {history.error && <Notice message={history.error.message} />}
                {history.data?.items.length === 0 && (
                  <Notice message="No recorded changes" />
                )}
                {history.data?.items.map((r) => (
                  <button key={r.seq} onClick={() => jump(r.seq)}>
                    #{r.seq} {r.operation}
                  </button>
                ))}
              </>
            )}
          </div>
        ))}
      </section>
    </>
  );
}
const Evidence = lazy(() =>
  import("./Evidence").then((m) => ({ default: m.Evidence })),
);
const Metrics = lazy(() => import("./Metrics"));
function Explorer() {
  const [compact, collapse] = useState(false);
  const until = useRef<number | null>(null);
  const { view: currentView, navigate, id, seq, select } = useSelection();
  const [finding, find] = useState(false);
  const analytics = [
    "memory",
    "query",
    "invariants",
    "concurrency",
    "call-graph",
  ].includes(currentView);
  const [speed, pace] = useState(1);
  const local = usePreferences("/sessions/" + id);
  const { pins } = local;
  const [focus, focusCode] = useState(false);
  const base = "/sessions/" + id;
  const session = useData<Session>(base);
  const state = useQuery({
    enabled: currentView === "explorer",
    ...dataQuery<Snapshot>(base + "/state?seq=" + seq),
    placeholderData: (old) => old,
  });
  useEffect(() => {
    if (currentView === "explorer" && session.data?.saved_sources)
      void loadSource();
  }, [session.data?.saved_sources, currentView]);
  const errors = useData<Page<{ seq: number; type_name: string }>>(
    currentView === "explorer" ? base + "/exceptions" : "",
  );
  const [playing, play] = useState(false);
  const first = (session.data?.discarded_events || 0) + 1;
  const max = Math.max(first, session.data?.last_observation_seq ?? first);
  const jump = (n: number) => select(id, Math.max(first, bounded(n, max)));
  const inspect = (n: number) => {
    jump(n);
    if (currentView !== "explorer") navigate("explorer");
  };
  function pin() {
    void local.save({
      pins: pins.includes(seq)
        ? pins.filter((n) => n !== seq)
        : [...pins, seq].sort((a, b) => a - b),
    });
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        (e.ctrlKey || e.metaKey) &&
        e.key.toLowerCase() === "k" &&
        !document.querySelector("dialog[open]")
      ) {
        e.preventDefault();
        play(false);
        find(true);
        return;
      }
      if (
        currentView !== "explorer" ||
        document.querySelector("dialog[open]") ||
        e.defaultPrevented ||
        e.altKey ||
        e.ctrlKey ||
        e.metaKey ||
        e.shiftKey ||
        !(e.target instanceof HTMLElement) ||
        e.target.isContentEditable ||
        e.target.closest("input,select,textarea,.monaco-editor,.react-flow")
      )
        return;
      if (e.key === "b") pin();
      if (e.key === " " && !e.target.closest("button,a,summary")) {
        e.preventDefault();
        if (seq < max) play((p) => !p);
      }
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") e.preventDefault();
      if (e.key === "ArrowRight") jump(seq + 1);
      if (e.key === "ArrowLeft") jump(seq - 1);
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [id, seq, max, first, currentView]);
  useEffect(() => {
    if (session.data && (seq < first || seq > max)) jump(seq);
  }, [seq, first, max, session.data]);
  useEffect(() => {
    if (currentView !== "explorer") {
      play(false);
      return;
    }
    if (!playing) {
      until.current = null;
      return;
    }
    if (state.isFetching) return;
    if (
      seq === max ||
      state.isError ||
      (until.current !== null && seq >= until.current)
    ) {
      play(false);
      return;
    }
    // Overlap one snapshot with the display interval. Never advance the
    // timeline ahead of the locals, even if reconstruction takes longer.
    let cancelled = false;
    const next = seq + 1;
    const ready = client
      .fetchQuery(dataQuery<Snapshot>(base + "/state?seq=" + next))
      .then((snapshot) => {
        const source = snapshot.frames[snapshot.frame_id]?.source_id;
        if (!cancelled && source != null)
          return client.prefetchQuery(dataQuery(base + "/sources/" + source));
      })
      // Let the normal event query show any reconstruction error.
      .catch(() => undefined);
    const timer = setTimeout(async () => {
      await ready;
      if (!cancelled) jump(next);
    }, 600 / speed);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [
    base,
    seq,
    playing,
    max,
    speed,
    currentView,
    state.isError,
    state.isFetching,
  ]);
  if (!session.data) return <Notice message={session.error?.message} />;
  const s = session.data;
  return (
    <>
      <div
        className={
          "shell" + (focus && currentView === "explorer" ? " focusMode" : "")
        }
      >
        <Sidebar compact={compact} />
        <div className="desk">
          <div className="summary">
            <div className="heading">
              <button
                className="collapse"
                aria-label="Toggle sidebar"
                aria-expanded={!compact}
                onClick={() => collapse(!compact)}
              >
                <PanelLeft />
              </button>
              <h1>
                {currentView === "explorer"
                  ? "Execution explorer"
                  : currentView.replace("-", " ")}
              </h1>
              <span className={"badge " + s.status}>{s.status}</span>
            </div>
            <div className="meta">
              <strong>
                {s.display_name ||
                  s.source_files?.[0]?.relative_path ||
                  s.target_display}
              </strong>
              <code>{id.slice(0, 8)}</code>
              {s.context && (
                <details>
                  <summary>Run context</summary>
                  {Object.entries(s.context).map(([k, v]) => (
                    <div key={k}>
                      {k} <code>{v}</code>
                    </div>
                  ))}
                </details>
              )}
              <span>
                {s.mode} · Python {s.python_version}
              </span>
              <span>
                {s.partial_count} partial · {s.gap_count} gaps
              </span>
              {s.reason}
            </div>
            <div className="jumpErrors">
              {currentView === "explorer" && (
                <Breakpoint
                  base={base}
                  seq={seq}
                  stop={() => play(false)}
                  start={(target, run) => {
                    if (run) {
                      until.current = target;
                      play(true);
                    } else jump(target);
                  }}
                />
              )}
              <button
                className="quick"
                onClick={() => {
                  play(false);
                  find(true);
                }}
              >
                <Search />
                Quick jump <kbd>Ctrl K</kbd>
              </button>
              {finding && (
                <Finder
                  session={s}
                  pins={pins}
                  inspect={inspect}
                  onClose={() => find(false)}
                />
              )}
              {currentView === "explorer" && (
                <>
                  {errors.data?.items.slice(0, 2).map((x) => (
                    <button
                      key={x.seq}
                      className="failure"
                      onClick={() => jump(x.seq)}
                    >
                      <AlertTriangle />
                      {x.type_name} #{x.seq}
                    </button>
                  ))}
                  {(errors.data?.items.length || 0) > 2 && (
                    <button onClick={() => navigate("exceptions")}>
                      All exceptions
                    </button>
                  )}
                  <button
                    title="Toggle focus mode"
                    aria-label="Toggle focus mode"
                    aria-pressed={focus}
                    onClick={() => focusCode(!focus)}
                  >
                    {focus ? <Minimize2 /> : <Maximize2 />}
                  </button>
                </>
              )}
            </div>
          </div>
          {JSON.parse(s.config_json).flight_events > 0 && (
            <div className="retention">
              <span>
                Flight history · events {first}–{max}
              </span>
              <div>
                <i style={{ width: (100 * (first - 1)) / max + "%" }} />
              </div>
              {first - 1} earlier events discarded · {max - first + 1} retained
            </div>
          )}
          {currentView === "overview" && <Overview session={s} />}
          {currentView === "variables" && (
            <Variables base={base} jump={inspect} />
          )}
          {currentView === "flaky" && (
            <section className="evidence">
              <h2>Flaky-test investigation</h2>
              {s.experiment ? (
                <>
                  <p>{s.experiment.warning}</p>
                  {s.experiment.attempts.map((t) => (
                    <button
                      key={t.attempt}
                      disabled={!t.session}
                      onClick={() => t.session && select(t.session, 1)}
                    >
                      Run {t.attempt} · seed {t.seed} · {t.outcome}
                    </button>
                  ))}
                  {s.experiment.clusters.map((c, i) => (
                    <p key={i}>
                      Failed runs {c.failed_attempts.join(", ")} ·{" "}
                      {c.comparability} ·{" "}
                      {c.binding.join(" / ") || "No ranked divergence"}
                    </p>
                  ))}
                </>
              ) : (
                <p>
                  Run{" "}
                  <code>
                    pyforix flaky test_bank.py::test_withdraw --runs 10
                  </code>{" "}
                  locally, then open an attempt. Repeated tests can repeat side
                  effects.
                </p>
              )}
            </section>
          )}
          {analytics && (
            <section className="evidence">
              <Suspense fallback={<Notice />}>
                <Metrics
                  key={currentView}
                  base={base}
                  jump={inspect}
                  view={currentView}
                />
              </Suspense>
            </section>
          )}
          {["exceptions", "tests", "compare"].includes(currentView) && (
            <Suspense fallback={<Notice />}>
              <Evidence
                key={currentView}
                id={id}
                select={(target, n) =>
                  target === id ? inspect(n) : select(target, n)
                }
                view={currentView}
              />
            </Suspense>
          )}
          {currentView === "explorer" && (
            <>
              <div
                className={
                  "workspace" + (state.isPlaceholderData ? " pending" : "")
                }
                inert={state.isPlaceholderData}
                aria-busy={state.isPlaceholderData}
              >
                {state.data ? (
                  <Details
                    local={local}
                    first={first}
                    failure={
                      errors.data?.items.find((x) => x.seq === state.data?.seq)
                        ?.type_name
                    }
                    files={s.source_files}
                    base={base}
                    state={state.data}
                    jump={jump}
                  />
                ) : (
                  <Notice
                    message={
                      s.observations === 0
                        ? "No observations were recorded."
                        : state.error?.message
                    }
                  />
                )}
              </div>
              <div className="transport controls">
                <button
                  aria-label="First retained event"
                  disabled={seq <= first}
                  onClick={() => jump(first)}
                >
                  <ChevronsLeft />
                </button>
                <button
                  aria-label="Step back"
                  disabled={seq <= first}
                  onClick={() => jump(seq - 1)}
                >
                  <ChevronLeft />
                </button>
                <button
                  className="primary"
                  aria-label="Play or pause"
                  aria-pressed={playing}
                  disabled={seq === max}
                  onClick={() => play(!playing)}
                >
                  {playing ? <Pause /> : <Play />}
                </button>
                <button
                  aria-label="Step forward"
                  disabled={seq >= max}
                  onClick={() => jump(seq + 1)}
                >
                  <ChevronRight />
                </button>
                <button
                  aria-label="Last event"
                  disabled={seq >= max}
                  onClick={() => jump(max)}
                >
                  <ChevronsRight />
                </button>
                <select
                  aria-label="Playback speed"
                  onChange={(e) => pace(+e.target.value)}
                  value={speed}
                >
                  {[0.5, 1, 2, 4].map((n) => (
                    <option value={n} key={n}>
                      {n}×
                    </option>
                  ))}
                </select>
                <input
                  style={
                    {
                      "--progress":
                        (100 * (seq - first)) / Math.max(1, max - first) + "%",
                    } as React.CSSProperties
                  }
                  aria-label="Timeline"
                  aria-valuetext={`Event ${seq} of ${max}`}
                  type="range"
                  min={first}
                  max={max}
                  value={seq}
                  onChange={(e) => jump(+e.target.value)}
                />
                <input
                  aria-label="Event number"
                  type="number"
                  min={first}
                  max={max}
                  value={seq}
                  onChange={(e) => jump(+e.target.value)}
                />{" "}
                / {max}{" "}
                <code
                  role="status"
                  aria-atomic="true"
                  aria-live={playing ? "off" : "polite"}
                >
                  Event {seq} ·{" "}
                  {state.isPlaceholderData ? "Loading" : state.data?.phase}{" "}
                  {state.data &&
                    !state.isPlaceholderData &&
                    (state.data.elapsed_ns / 1e6).toFixed(3) + " ms"}
                </code>
              </div>
              <div className="pins">
                {local.error && <span role="alert">{local.error}</span>}
                <button
                  disabled={local.busy}
                  aria-label="Bookmark event"
                  title="Bookmark event (B)"
                  aria-pressed={pins.includes(seq)}
                  onClick={pin}
                >
                  <Bookmark />
                  {pins.includes(seq) ? "Saved" : "Bookmark"}
                </button>
                {pins.map((n) => (
                  <button key={n} onClick={() => jump(n)}>
                    #{n}
                  </button>
                ))}
                {!pins.length && (
                  <span>
                    Press <kbd>B</kbd> to bookmark an event for this session
                  </span>
                )}
              </div>
              <div className="eventLog">
                <Timeline
                  pins={pins}
                  first={first}
                  max={max}
                  base={base}
                  jump={jump}
                />
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
function App() {
  const id = useSelection((s) => s.id);
  const select = useSelection((s) => s.select);
  const help = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        e.key === "?" &&
        e.target instanceof HTMLElement &&
        !e.target.closest("input,select,textarea,.monaco-editor")
      )
        help.current?.showModal();
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  return (
    <>
      <header>
        <a className="brand" href="/sessions">
          <svg viewBox="0 0 32 32" aria-hidden="true">
            <path
              d="M4 7L15 1L28 8L17 14Z M4 12L17 19L28 13V19L17 25L4 18Z M4 23L13 28L8 31L4 29Z"
              fill="currentColor"
            />
          </svg>
          PyForix
        </a>
        <button onClick={() => select("", 1)}>
          <Archive />
          Recordings
        </button>
        <span className="local">Local workspace</span>
        <button
          aria-label="Keyboard shortcuts"
          title="Keyboard shortcuts (?)"
          onClick={() => help.current?.showModal()}
        >
          <Keyboard />
        </button>
        <a href="/settings" aria-label="Settings">
          <SlidersHorizontal />
          <span>Settings</span>
        </a>
        <a href="/docs" aria-label="Docs">
          <BookOpen />
          <span>Docs</span>
        </a>
      </header>
      <dialog ref={help} aria-label="Keyboard shortcuts">
        <h2>
          Explorer shortcuts
          <button aria-label="Close" onClick={() => help.current?.close()}>
            <X />
          </button>
        </h2>
        {[
          ["←  →", "Step through events"],
          ["Space", "Play or pause"],
          ["B", "Toggle bookmark"],
          ["Ctrl / ⌘ K", "Find a view, file or event"],
          ["?", "Keyboard shortcuts"],
          ["Esc", "Close dialog"],
        ].map(([key, label]) => (
          <p key={key}>
            {label}
            <kbd>{key}</kbd>
          </p>
        ))}
      </dialog>
      {id ? (
        <Explorer key={id} />
      ) : ["settings", "docs"].includes(location.pathname.slice(1)) ? (
        <Guidance settings={location.pathname === "/settings"} />
      ) : (
        <Library />
      )}
    </>
  );
}
class Boundary extends React.Component<
  React.PropsWithChildren,
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? (
      <main className="library">
        <h1>View unavailable</h1>
        <p>Reload the recording or choose another session.</p>
        <a href="/sessions">Recordings</a>
      </main>
    ) : (
      this.props.children
    );
  }
}
const root = createRoot(document.getElementById("root")!);
async function boot() {
  const ticket = location.hash.slice(1);
  if (ticket)
    history.replaceState(
      null,
      "",
      location.pathname === "/"
        ? "/sessions"
        : location.pathname + location.search,
    );
  if (ticket)
    await request("/bootstrap", {
      method: "POST",
      headers: { "X-Ticket": ticket },
    });
  await request("/health");
  root.render(
    <QueryClientProvider client={client}>
      <Boundary>
        <App />
      </Boundary>
    </QueryClientProvider>,
  );
}
boot().catch(() =>
  root.render(
    <Notice message="Open the one-time launch file printed by pyforix dashboard." />,
  ),
);
