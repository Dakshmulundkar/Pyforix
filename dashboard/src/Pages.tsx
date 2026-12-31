import { Project } from "./Project";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Page, Session, request } from "./data";

export function Guidance({ settings }: { settings: boolean }) {
  return (
    <main className="library">
      <h1>{settings ? "Recording settings" : "Using PyForix"}</h1>
      {settings ? (
        <>
          <Project />
          <h2>Manual configuration example</h2>
          <p>
            Change pyforix.toml in the recording directory before the next run.
            The explorer displays the redacted options used by each recording in
            its overview.
          </p>
          <pre>{`[recording]
mode = "standard"
capture_globals = false
capture_source = false
max_events = 100000
checkpoint_interval = 100
exclude_paths = ["private/**"]

[privacy]
redact_secrets = true
exclude_variables = ["customer_name"]
index_text_values = false`}</pre>
          <p>
            Lightweight mode skips local values and lines. Deep mode expands
            object limits. Both memory sampling and recording new threads
            require explicit opt-in.
          </p>
          <p>
            PYFORIX_HOME selects the private data directory. An absolute
            storage.home can also be configured. Keep the launcher and
            recordings private. Review names, paths and numbers before sharing
            any export.
          </p>
        </>
      ) : (
        <>
          <p>
            Use CPython 3.12, 3.13 or 3.14 in a trusted project. The local wheel
            includes the dashboard. Substitute your program for app.py.
          </p>
          <pre>{`python -m pip install --upgrade "pyforix[all]"
pyforix record app.py
pyforix dashboard`}</pre>
          <p>
            The buggy banking example in the repository intentionally fails.
            Open the failed recording, jump to AssertionError and step back to
            inspect the balance. Left and right arrows navigate outside editors.
            A line event shows values before the line runs. The previous line is
            a possible explanation for a change.
          </p>
          <h2>Recording from Python</h2>
          <pre>{`from pyforix import Recorder
with Recorder(root=".") as rec:
    process_order()
print(rec.session_id)`}</pre>
          <p>
            Only run trusted targets. A gap interrupts replay until the next
            valid checkpoint. For missing source, review the files and opt in
            with capture_source. A new capture cannot replace a missing
            historical revision. Use pyforix recover with a session UUID after
            an interrupted write.
          </p>
          <p>
            For contributions see CONTRIBUTING.md. Run pytest, Ruff, strict mypy
            and the production builds locally. Leave recordings out of change
            requests.
          </p>
        </>
      )}
      <a href="/sessions">Browse recordings</a>
    </main>
  );
}

type Binding = { frame_id: string; variable_name: string };
type Change = {
  seq: number;
  operation: string;
  type_tag: string | null;
  scalar_number: number | null;
  value_status: string;
};
export function Variables({
  base,
  jump,
}: {
  base: string;
  jump: (n: number) => void;
}) {
  const [search, setSearch] = useState("");
  const [cursor, setCursor] = useState(0);
  const [after, setAfter] = useState(0);
  const [active, choose] = useState<Binding>();
  const rows = useQuery({
    queryKey: [base, "catalog", search, cursor],
    queryFn: ({ signal }) =>
      request<Page<Binding>>(
        base +
          "/variables?limit=40&search=" +
          encodeURIComponent(search) +
          "&cursor=" +
          cursor,
        { signal },
      ),
  });
  const history = useQuery({
    queryKey: [base, "variable", active, after],
    enabled: !!active,
    queryFn: ({ signal }) =>
      request<Page<Change>>(
        base +
          "/variables/history?frame_id=" +
          active!.frame_id +
          "&name=" +
          encodeURIComponent(active!.variable_name) +
          "&cursor=" +
          after,
        { signal },
      ),
  });
  return (
    <section className="evidence">
      <h2>Recorded bindings</h2>
      <input
        aria-label="Find variable"
        placeholder="Find variable"
        value={search}
        onChange={(e) => {
          setSearch(e.target.value);
          setCursor(0);
          choose(undefined);
        }}
        maxLength={256}
      />
      {rows.error?.message}
      {rows.data?.items.length === 0 && <p>No matching bindings</p>}
      <div>
        {rows.data?.items.map((r) => (
          <button
            key={r.frame_id + ":" + r.variable_name}
            onClick={() => {
              choose(r);
              setAfter(0);
            }}
          >
            {r.frame_id} · {r.variable_name}
          </button>
        ))}
      </div>
      {cursor > 0 && (
        <button onClick={() => setCursor(cursor - 40)}>
          Previous bindings
        </button>
      )}
      {rows.data?.has_more && (
        <button onClick={() => setCursor(cursor + 40)}>Next bindings</button>
      )}
      {active && (
        <>
          <h2>
            {active.frame_id} · {active.variable_name}
          </h2>
          {history.error?.message}
          {history.data?.items.map((r) => (
            <button key={r.seq} onClick={() => jump(r.seq)}>
              #{r.seq} {r.operation} · {r.type_tag || r.value_status}{" "}
              {r.scalar_number}
            </button>
          ))}
          {after > 0 && (
            <button onClick={() => setAfter(after - 100)}>
              Earlier changes
            </button>
          )}
          {history.data?.has_more && (
            <button onClick={() => setAfter(after + 100)}>Later changes</button>
          )}
        </>
      )}
    </section>
  );
}
export function Overview({ session: s }: { session: Session }) {
  return (
    <section className="evidence">
      <h2>{s.display_name || "Session overview"}</h2>
      <dl className="facts">
        {[
          ["Observations", s.observations?.toLocaleString()],
          [
            "Duration",
            s.duration_ns == null
              ? "Unavailable"
              : (s.duration_ns / 1e6).toFixed(2) + " ms",
          ],
          ["Masked sources", s.saved_sources + " / " + s.source_count],
          ["Database", ((s.database_bytes ?? 0) / 1024).toFixed(1) + " KiB"],
          ["Peak queue", s.queue_peak ?? "Unknown"],
          ["Queue waits", s.backpressure_count ?? "Unknown"],
          ["Dropped events", s.dropped_events],
          ["Truncated events", s.truncated_count],
        ].map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <p>
        Recorded {new Date(s.created_at).toLocaleString()} · <code>{s.id}</code>
      </p>
      {s.notes && <pre>{s.notes}</pre>}
      <details>
        <summary>Effective recording options</summary>
        <pre>{JSON.stringify(JSON.parse(s.config_json), null, 2)}</pre>
      </details>
    </section>
  );
}
