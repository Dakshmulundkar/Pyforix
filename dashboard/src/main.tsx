import React, { useState, useRef, useEffect, Suspense, lazy } from "react";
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
  ChevronLeft,
  ChevronRight,
  Play,
  Pause,
  Upload,
  ArrowDownToLine,
  Trash2,
  Layers,
} from "lucide-react";
import {
  request,
  api,
  bounded,
  changed,
  Session,
  Frame,
  Row,
  Snapshot,
  Page,
} from "./data";
import "./style.css";
import { Variables, Overview, Guidance } from "./Pages";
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
const address = (id: string, view: string, n: number) =>
  view === "compare"
    ? "/compare?candidate=" + id + "&seq=" + n
    : "/sessions/" + id + (view === "overview" ? "" : "/" + view) + "?seq=" + n;
let currentView = initialId ? viewed : "explorer";
window.addEventListener("popstate", () => location.reload());

const Source = lazy(() => import("./Source"));
const client = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 30000, gcTime: 60000 },
  },
});
const useSelection = create<{
  id: string;
  seq: number;
  select: (id: string, seq: number) => void;
}>((set, get) => ({
  id: initialId,
  seq: initialSeq,
  select: (id, seq) => {
    const different = get().id !== id;
    if (different) currentView = "explorer";
    const url = id ? address(id, currentView, seq) : "/sessions";
    if (different) history.pushState(null, "", url);
    else history.replaceState(null, "", url);
    set({ id, seq });
  },
}));
function useData<T>(path: string) {
  return useQuery<T>({
    queryKey: [path],
    queryFn: ({ signal }) => request<T>(path, { signal }),
    enabled: !!path,
  });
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
  const [editing, edit] = useState<Session | null>(null);
  const [error, setError] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const list = useData<Page<Session>>("/sessions?cursor=" + offset);
  const { select } = useSelection();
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
      <div className="flex items-center justify-between">
        <div>
          <small>LOCAL WORKSPACE</small>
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
        <button onClick={() => file.current?.click()}>
          <Upload /> Import recording
        </button>
      </div>
      <p>
        Inspect a Python execution. Recorded locals can contain sensitive data.
      </p>
      {error && <Notice message={error} />}
      <input
        aria-label="Search displayed sessions"
        placeholder="Search this page"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      />
      {editing && (
        <form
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
            aria-label="Display name"
            maxLength={80}
            value={editing.display_name || ""}
            onChange={(e) => edit({ ...editing, display_name: e.target.value })}
          />
          <input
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
      ) : !list.data.items.length ? (
        <section>
          <h2>No recordings yet</h2>
          <code>pyforix record path/to/script.py</code>
        </section>
      ) : (
        list.data.items
          .filter((s) =>
            [s.id, s.status, s.display_name, s.notes]
              .join(" ")
              .toLowerCase()
              .includes(filter.toLowerCase()),
          )
          .map((s) => (
            <section key={s.id} className="row">
              <button
                className="session"
                onClick={() => select(s.id, (s.discarded_events || 0) + 1)}
              >
                <span className={s.status}>{s.status}</span>
                <strong>{s.display_name || s.id.slice(0, 8)}</strong>
                <span>{new Date(s.created_at).toLocaleString()}</span>
                <span>
                  {s.last_committed_seq - (s.discarded_events || 0)} events
                </span>
                <span>Python {s.python_version}</span>
              </button>
              {s.status !== "recording" && (
                <button onClick={() => edit(s)}>Edit</button>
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
            </section>
          ))
      )}
      <div className="controls">
        <button disabled={!offset} onClick={() => setOffset(offset - 100)}>
          Previous
        </button>
        <button
          disabled={!list.data?.has_more}
          onClick={() => setOffset(offset + 100)}
        >
          Next
        </button>
      </div>
    </div>
  );
}
function Timeline({
  base,
  jump,
  first,
}: {
  first: number;
  base: string;
  jump: (n: number) => void;
}) {
  const { seq } = useSelection();
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(0);
  const cursor = filter ? page : Math.floor((seq - first) / 250) * 250;
  const events = useData<Page<Row>>(
    base +
      "/events?limit=250&cursor=" +
      cursor +
      (filter ? "&event_type=" + filter : ""),
  );
  const ref = useRef<HTMLDivElement>(null);
  const v = useVirtualizer({
    count: events.data?.items.length || 0,
    getScrollElement: () => ref.current,
    estimateSize: () => 51,
    overscan: 5,
  });
  useEffect(() => {
    if (events.data && !filter)
      v.scrollToIndex(seq - cursor - first, { align: "auto" });
  }, [events.data, seq]);
  return (
    <section>
      <h2>
        Timeline{" "}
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
        {!events.data?.items.length && (
          <Notice
            message={
              events.error?.message ||
              (events.data ? "No matching events" : undefined)
            }
          />
        )}
        <div style={{ height: v.getTotalSize(), position: "relative" }}>
          {v.getVirtualItems().map((item) => {
            const r = events.data!.items[item.index];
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
                  <br />
                  {r.type_name || r.function_name}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
function Details({
  files,
  base,
  state,
  jump,
}: {
  base: string;
  files: Session["source_files"];
  state: Snapshot;
  jump: (n: number) => void;
}) {
  const [chosen, choose] = useState("");
  const [name, setName] = useState("");
  const id = state.stack.includes(chosen) ? chosen : state.frame_id;
  const frame = state.frames[id];
  const prev = useData<Snapshot>(
    state.seq > 1 ? base + "/state?seq=" + (state.seq - 1) : "",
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
  return (
    <>
      <section className="stackPanel">
        <h2>Source files</h2>
        {files?.map((file) => (
          <button
            key={file.source_id}
            title={"First observation #" + file.seq}
            onClick={() => jump(file.seq)}
          >
            {file.relative_path} · #{file.seq}
          </button>
        ))}
        <h2>Call stack</h2>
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
              {state.frames[fid].function} · {fid}
            </button>
          ))}
        </div>
      </section>
      <section>
        <h2>
          {source.data?.relative_path || frame.function}
          <code>L{frame.line}</code>
        </h2>
        {source.data?.content_text ? (
          <Suspense fallback={<Notice />}>
            <Source
              text={source.data.content_text}
              line={frame.line}
              previous={
                id === state.frame_id ? state.previous_observed_line : undefined
              }
            />
          </Suspense>
        ) : (
          <Notice
            message={
              source.error?.message ||
              (source.data
                ? "Source " +
                  source.data.capture_status +
                  ". Enable capture_source in pyforix.toml before recording."
                : undefined)
            }
          />
        )}
      </section>
      <section className="bindingsPanel">
        <h2>
          Variables <small>{frame.quality}</small>
        </h2>
        {!Object.keys(frame.locals).length && (
          <Notice message="No locals observed" />
        )}
        {Object.entries(frame.locals).map(([k, v]) => (
          <div key={k} className="variable">
            <button
              className={
                changed(prev.data?.frames[id], frame, k) ? "changed" : ""
              }
              onClick={() => setName(k)}
            >
              {k}
            </button>
            <small>{v.type}</small>
            <code>
              {v.value !== undefined ? JSON.stringify(v.value) : v.type}
            </code>
            {name === k && (
              <>
                <pre>{JSON.stringify(v, null, 2)}</pre>
                <p>Binding history</p>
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
import { Evidence } from "./Evidence";
const Metrics = lazy(() => import("./Metrics"));
function Explorer() {
  const analytics = [
    "memory",
    "query",
    "invariants",
    "concurrency",
    "call-graph",
  ].includes(currentView);
  const [expanded, expand] = useState(analytics);
  const { id, seq, select } = useSelection();
  const base = "/sessions/" + id;
  const session = useData<Session>(base);
  const state = useData<Snapshot>(base + "/state?seq=" + seq);
  const errors = useData<Page<{ seq: number; type_name: string }>>(
    base + "/exceptions",
  );
  const [playing, play] = useState(false);
  const max = Math.max(1, session.data?.last_committed_seq || 1);
  const first = (session.data?.discarded_events || 0) + 1;
  const jump = (n: number) => select(id, Math.max(first, bounded(n, max)));
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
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
      if (e.key === "ArrowRight") jump(seq + 1);
      if (e.key === "ArrowLeft") jump(seq - 1);
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [id, seq, max, first]);
  useEffect(() => {
    if (session.data && (seq < first || seq > max)) jump(seq);
  }, [seq, first, max, session.data]);
  useEffect(() => {
    if (!playing) return;
    if (state.isFetching) return;
    if (seq === max || state.isError) {
      play(false);
      return;
    }
    const t = setTimeout(() => jump(seq + 1), 600);
    return () => clearTimeout(t);
  }, [seq, playing, max, state.isError, state.isFetching]);
  if (!session.data) return <Notice message={session.error?.message} />;
  const s = session.data;
  return (
    <>
      <nav className="views" aria-label="Recording views">
        {[
          "overview",
          "explorer",
          "variables",
          "tests",
          "exceptions",
          "query",
          "memory",
          "call-graph",
          "concurrency",
          "flaky",
          "invariants",
          "compare",
        ].map((v) => (
          <a
            key={v}
            aria-current={currentView === v ? "page" : undefined}
            href={address(id, v, seq)}
          >
            {v.replace("-", " ")}
          </a>
        ))}
      </nav>
      {currentView === "overview" && <Overview session={s} />}
      {currentView === "variables" && <Variables base={base} jump={jump} />}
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
                  Failed runs {c.failed_attempts.join(", ")} · {c.comparability}{" "}
                  · {c.binding.join(" / ") || "No ranked divergence"}
                </p>
              ))}
            </>
          ) : (
            <p>
              Run{" "}
              <code>pyforix flaky test_bank.py::test_withdraw --runs 10</code>{" "}
              locally, then open an attempt. Repeated tests can repeat side
              effects.
            </p>
          )}
        </section>
      )}
      <div className="summary">
        <h1>Execution explorer</h1>
        <span className={s.status}>{s.status}</span>
        <code>{id.slice(0, 8)}</code>
        <span>
          {s.mode} · Python {s.python_version}
        </span>
        <span>
          {s.partial_count} partial · {s.gap_count} gaps
        </span>
        {s.reason}
        {JSON.parse(s.config_json).flight_events > 0 && (
          <span>
            Flight history · events {first}–{max} · {s.reason || s.status}
          </span>
        )}
        {first > 1 && <span>{first - 1} earlier events discarded</span>}
        {errors.data?.items.map((x) => (
          <button key={x.seq} className="failed" onClick={() => jump(x.seq)}>
            {x.type_name} #{x.seq}
          </button>
        ))}
      </div>
      <details
        open={expanded}
        className="evidence"
        onToggle={(e) => expand(e.currentTarget.open)}
      >
        <summary>Query, invariants, memory and calls · Lanes</summary>
        {expanded && (
          <Suspense fallback={<Notice />}>
            <Metrics base={base} jump={jump} view={currentView} />
          </Suspense>
        )}
      </details>
      <Evidence id={id} select={select} view={currentView} />
      <div className="workspace">
        {state.data ? (
          <Details
            files={s.source_files}
            base={base}
            state={state.data}
            jump={jump}
          />
        ) : (
          <Notice
            message={
              state.isError &&
              seq === max &&
              s.status !== "recording" &&
              !s.dropped_events
                ? "End of recording. Step back to inspect the last observation."
                : state.error?.message
            }
          />
        )}
      </div>
      <div className="controls">
        <button
          aria-label="Step back"
          disabled={seq <= first}
          onClick={() => jump(seq - 1)}
        >
          <ChevronLeft />
        </button>
        <button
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
        <input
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
          Event {seq} · {state.data?.phase}{" "}
          {state.data && (state.data.elapsed_ns / 1e6).toFixed(3) + " ms"}
        </code>
      </div>
      <div className="eventLog">
        <Timeline first={first} base={base} jump={jump} />
      </div>
    </>
  );
}
function App() {
  const { id, select } = useSelection();
  return (
    <>
      <header>
        <Activity /> PyForix{" "}
        <button onClick={() => select("", 1)}>
          <Layers /> Recordings
        </button>
        <a href="/settings">Settings</a>
        <a href="/docs">Docs</a>
        <small>LOCAL</small>
      </header>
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
  if (ticket) history.replaceState(null, "", "/sessions");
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
