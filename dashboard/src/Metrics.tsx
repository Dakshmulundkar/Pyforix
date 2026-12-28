import { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { ReactFlow, Background, Controls } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Legend,
  Tooltip,
} from "recharts";
import { request } from "./data";
type Call = {
  id: string;
  parent_id?: string;
  relative_path: string;
  exceptions: number;
  function_name: string;
  entered_seq: number;
  inclusive_ns: number | null;
  exclusive_ns: number | null;
  thread_id: string;
  task_id?: string;
  exited_seq?: number;
};
type Report = {
  shared_observations: {
    name: string;
    before: number;
    after: number;
    first_lane: string;
    second_lane: string;
  }[];
  frames: Call[];
  peaks: { sampled_rss_bytes?: number; python_peak_bytes?: number };
  nodes: {
    function: string;
    calls: number;
    timed_calls: number;
    inclusive_ns: number;
  }[];
  gc: {
    snapshot_status: string;
    collections: number;
    collected: number;
    uncollectable: number;
  } | null;
  allocation_sites: {
    relative_path: string;
    line: number;
    net_bytes: number;
    net_blocks: number;
  }[];
  trends: Record<
    string,
    {
      sample_count: number;
      delta_bytes: number;
      bytes_per_event: number;
      sustained_growth: boolean;
    }
  >;
  samples: {
    seq: number;
    rss_bytes: number;
    python_current_bytes: number;
    python_peak_bytes: number;
  }[];
  warning: string;
  truncated: boolean;
  findings: { name: string; result: string; seq: number }[];
};
type Hit = {
  seq: number;
  function_name: string;
  variable_name: string;
  scalar_number: number | null;
  value_status: string;
  duration_ms?: number;
};
export default function Metrics({
  base,
  jump,
  view,
}: {
  base: string;
  view: string;
  jump: (seq: number) => void;
}) {
  const info = useQuery({
    queryKey: [base, "metrics"],
    queryFn: () => request<Report>(base + "/metrics"),
  });
  const [text, setText] = useState(
    'FIND EVENTS WHERE variable = "balance" AND value < 10000 LIMIT 50',
  );
  const [cursor, seek] = useState(0);
  const [expression, set] = useState("");
  const result = useQuery({
    queryKey: [base, "query", expression, cursor],
    enabled: !!expression,
    queryFn: ({ signal }) =>
      request<{
        items: Hit[];
        next_cursor: number | null;
        elapsed_ms: number;
        warnings: string[];
      }>(base + "/query", {
        method: "POST",
        signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expression, cursor }),
      }),
  });
  const [selectedLane, setLane] = useState("");
  const [filter, setFilter] = useState("");
  useEffect(() => {
    if (info.data)
      document.getElementById(view)?.scrollIntoView({ block: "nearest" });
  }, [view, info.data]);
  if (!info.data) return <p>{info.error?.message || "Loading…"}</p>;
  const {
    frames: all,
    samples,
    findings,
    warning,
    truncated,
    gc,
    allocation_sites,
    trends,
    nodes,
  } = info.data;
  const laneId = (f: Call) => f.thread_id + "/" + (f.task_id || "sync");
  const frames = all.filter(
    (f) =>
      (!selectedLane || laneId(f) === selectedLane) &&
      f.function_name.toLowerCase().includes(filter.toLowerCase()),
  );
  const calls = frames.slice(0, 60);
  const lanes = Array.from(
    new Set(frames.map((f) => f.thread_id + "/" + (f.task_id || "sync"))),
  );
  const end = Math.max(1, ...frames.map((f) => f.exited_seq || f.entered_seq));
  return (
    <div>
      <form
        id="query"
        onSubmit={(e) => {
          e.preventDefault();
          seek(0);
          set(text);
        }}
      >
        <label>
          Historical query{" "}
          <input
            style={{ width: "65%" }}
            value={text}
            onChange={(e) => setText(e.target.value)}
            maxLength={1024}
            required
          />
        </label>
        <button>Find events</button>
      </form>
      {result.error?.message}
      {result.data?.items.length === 0 && <p>No matches</p>}
      {result.data?.items.map((v, i) => (
        <button key={i} onClick={() => jump(v.seq)}>
          #{v.seq} {v.function_name} {v.variable_name}{" "}
          {v.duration_ms != null
            ? v.duration_ms.toFixed(3) + " ms"
            : (v.scalar_number ?? v.value_status)}
        </button>
      ))}
      {result.data && (
        <p role="status">
          {result.data.items.length} matches on this page ·{" "}
          {result.data.elapsed_ms} ms {result.data.warnings.join(" ")}
          {cursor > 0 && <button onClick={() => seek(0)}>First results</button>}
          {result.data.next_cursor != null && (
            <button onClick={() => seek(result.data?.next_cursor ?? 0)}>
              More results
            </button>
          )}
        </p>
      )}
      <p>{warning}</p>
      <h2 id="invariants">Invariant checks</h2>
      {!findings.length && (
        <p>
          No explicit checks in this session. Use recorder.check with a
          registered predicate.
        </p>
      )}
      {findings.map((f, i) => (
        <button key={i} disabled={!f.seq} onClick={() => jump(f.seq)}>
          {f.name} · {f.result}
        </button>
      ))}
      <h2 id="memory">Memory samples · bytes</h2>
      {samples.length > 0 && (
        <p>
          Highest sampled RSS ·{" "}
          {info.data.peaks.sampled_rss_bytes?.toLocaleString() ?? "unavailable"}{" "}
          bytes · Python peak{" "}
          {info.data.peaks.python_peak_bytes?.toLocaleString()} bytes
        </p>
      )}
      {samples.length ? (
        <ResponsiveContainer width="100%" height={220}>
          <LineChart data={samples}>
            <XAxis dataKey="seq" />
            <YAxis width={90} />
            <Legend />
            <Tooltip />
            <Line
              isAnimationActive={false}
              dataKey="rss_bytes"
              stroke="#afaaff"
            />
            <Line
              isAnimationActive={false}
              dataKey="python_current_bytes"
              stroke="#54e3cf"
            />
            <Line
              isAnimationActive={false}
              dataKey="python_peak_bytes"
              stroke="#f4af5b"
            />
          </LineChart>
        </ResponsiveContainer>
      ) : (
        <p>Record with --memory to capture samples.</p>
      )}
      {Object.entries(trends).map(([key, t]) => (
        <p key={key}>
          {key} · {t.sample_count} samples · {t.delta_bytes} byte change ·{" "}
          {t.bytes_per_event.toFixed(2)} bytes/event{" "}
          {t.sustained_growth &&
            "· Increased at every sample. Investigate retention."}
        </p>
      ))}
      {gc && (
        <>
          <h2>Allocation changes · {gc.snapshot_status}</h2>
          <p>
            {gc.collections} GC cycles · {gc.collected} objects collected ·{" "}
            {gc.uncollectable} uncollectable
          </p>
          {allocation_sites.map((site) => (
            <div key={site.relative_path + ":" + site.line}>
              {site.relative_path} L{site.line} · +{site.net_bytes} bytes ·{" "}
              {site.net_blocks} net blocks
            </div>
          ))}
          <p>
            Net positive differences at shutdown. Live objects can be
            intentional.
          </p>
        </>
      )}
      <h2 id="call-graph">Hot functions · observed inclusive time</h2>
      {[...nodes]
        .filter((n) => n.timed_calls > 0)
        .sort((a, b) => b.inclusive_ns - a.inclusive_ns)
        .slice(0, 10)
        .map((n) => (
          <div key={n.function}>
            {n.function} · {n.timed_calls}/{n.calls} calls timed ·{" "}
            {(n.inclusive_ns / 1e6).toFixed(3)} ms
          </div>
        ))}
      <h2 id="concurrency">Execution lanes · observation order</h2>
      {info.data.shared_observations.length > 0 && (
        <div>
          <h3>Global changes seen by overlapping calls</h3>
          <p>
            Review synchronization around these observations. The recorder
            cannot identify which lane wrote the value.
          </p>
          {info.data.shared_observations.map((h) => (
            <div key={h.name + h.after}>
              {h.name}
              <button onClick={() => jump(h.before)}>
                {h.first_lane} #{h.before}
              </button>
              <button onClick={() => jump(h.after)}>
                {h.second_lane} #{h.after}
              </button>
            </div>
          ))}
        </div>
      )}
      <p>
        Overlapping observations can include waiting or suspension. Sequence
        order alone cannot establish causation or a data race.
      </p>
      <label>
        Thread / task{" "}
        <select value={selectedLane} onChange={(e) => setLane(e.target.value)}>
          <option value="">All lanes</option>
          {Array.from(new Set(all.map(laneId))).map((l) => (
            <option key={l}>{l}</option>
          ))}
        </select>
      </label>
      <label>
        {" "}
        Filter functions{" "}
        <input value={filter} onChange={(e) => setFilter(e.target.value)} />
      </label>
      {!frames.length && <p>No matching calls</p>}
      {lanes.map((lane) => (
        <div key={lane}>
          {lane}
          <div
            style={{ height: 26, position: "relative", background: "#080e19" }}
          >
            {frames
              .filter((f) => f.thread_id + "/" + (f.task_id || "sync") === lane)
              .map((f) => (
                <button
                  key={f.id}
                  aria-label={f.function_name + " #" + f.entered_seq}
                  title={f.function_name + " #" + f.entered_seq}
                  onClick={() => jump(f.entered_seq)}
                  style={{
                    position: "absolute",
                    left: ((f.entered_seq - 1) / end) * 100 + "%",
                    width:
                      (((f.exited_seq || f.entered_seq) - f.entered_seq + 1) /
                        end) *
                        100 +
                      "%",
                    minWidth: 3,
                    padding: 0,
                    top: 4,
                    height: 17,
                    background: "#586bc4",
                  }}
                />
              ))}
          </div>
        </div>
      ))}
      <h2>Call tree · first {calls.length} activations</h2>
      {calls.length > 0 && (
        <div style={{ height: 240 }}>
          <ReactFlow
            colorMode="dark"
            fitView
            nodesDraggable={false}
            nodesConnectable={false}
            nodes={calls.map((c, i) => ({
              id: c.id,
              position: { x: (i % 4) * 200, y: Math.floor(i / 4) * 120 },
              data: {
                label:
                  c.function_name +
                  " · " +
                  c.id +
                  (c.exceptions ? " · " + c.exceptions + " exceptions" : ""),
              },
            }))}
            edges={calls
              .filter((c) => calls.some((p) => p.id === c.parent_id))
              .map((c) => ({ source: c.parent_id!, target: c.id, id: c.id }))}
            onNodeClick={(_, n) =>
              jump(calls.find((c) => c.id === n.id)!.entered_seq)
            }
          >
            <Background />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
      )}
      {truncated && <p>First 1000 frames shown</p>}
      <table>
        <thead>
          <tr>
            <th>Activation</th>
            <th>Source</th>
            <th>Exceptions</th>
            <th>Thread</th>
            <th>Inclusive ns</th>
            <th>Exclusive ns</th>
          </tr>
        </thead>
        <tbody>
          {frames.map((c) => (
            <tr key={c.id}>
              <td>
                <button onClick={() => jump(c.entered_seq)}>
                  {c.id} {c.function_name}
                </button>
              </td>
              <td>{c.relative_path}</td>
              <td>{c.exceptions}</td>
              <td>{c.thread_id}</td>
              <td>{c.inclusive_ns ?? "unknown"}</td>
              <td>{c.exclusive_ns ?? "unknown"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
