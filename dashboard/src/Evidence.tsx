import { GitHistory } from "./GitHistory";
import { useState } from "react";
import { useQuery, useInfiniteQuery } from "@tanstack/react-query";
import { Page, Session, request } from "./data";

type Test = {
  node_id: string;
  attempt: number;
  evidence?: {
    seq: number;
    assertion?: string;
    line: number;
    traceback: [string, number][];
  };
  phase: string;
  outcome: string;
  start_seq: number;
  end_seq: number;
};
type Finding = {
  likely_cause?: string;
  confidence: string;
  seq: number;
  exception: string;
  warning: string;
  candidates: { name: string; last_change: number; reason: string }[];
};
type Point = {
  seq: number;
  scalar_number: number | null;
  line: number;
  type_tag: string | null;
  operation: string;
  source_id: number;
  previous_observed_line: number | null;
};
function label(p: Point) {
  return (
    p.scalar_number ??
    (p.type_tag === "null"
      ? "null"
      : p.type_tag
        ? p.type_tag + " · private"
        : p.operation)
  );
}
type Structural = {
  seq: number | null;
  function: string;
  event_type: string;
  type_name?: string;
};
type Difference = {
  variable: string;
  function: string;
  kind: string;
  baseline?: Point;
  candidate: Point;
};
type Comparison = {
  performance_regressions: {
    function: string;
    candidate_seq: number;
    delta_ns: number;
  }[];
  timing_changes: {
    function: string;
    baseline_seq: number;
    candidate_seq: number;
    baseline_ns: number;
    candidate_ns: number;
    delta_ns: number;
  }[];
  performance_warning: string;
  memory_peaks: Record<
    string,
    { sampled_rss_bytes: number | null; python_peak_bytes: number }
  >;
  comparability: string;
  confidence: string;
  first_observed?: Difference;
  scope: string;
  warnings: string[];
  incompatible: string[];
  differences: Difference[];
  structural_differences: {
    kind: string;
    baseline?: Structural;
    candidate?: Structural;
  }[];
  candidate_divergence?: Difference;
};
function LinkedPoint({
  title,
  id,
  point,
  select,
}: {
  title: string;
  id: string;
  point: Point;
  select: (id: string, seq: number) => void;
}) {
  const source = useQuery({
    queryKey: ["version", id, point.source_id],
    queryFn: ({ signal }) =>
      request<{
        relative_path: string;
        content_text: string | null;
        content_hash: string;
      }>("/sessions/" + id + "/sources/" + point.source_id, { signal }),
  });
  const line = point.previous_observed_line || point.line;
  return (
    <section className={"point " + title.toLowerCase()}>
      <h3>{title}</h3>
      <button onClick={() => select(id, point.seq)}>
        #{point.seq} · {label(point)}
      </button>
      {source.data && (
        <p>
          {source.data.relative_path} · {source.data.content_hash.slice(0, 10)}
        </p>
      )}
      {source.data?.content_text && line ? (
        <pre>
          {source.data.content_text
            .split("\n")
            .slice(Math.max(0, line - 2), line + 1)
            .map((s, i) => (
              <div
                key={i}
                className={i + Math.max(1, line - 1) === line ? "current" : ""}
              >
                {i + Math.max(1, line - 1)} {s}
              </div>
            ))}
        </pre>
      ) : (
        <p>
          {source.error?.message ||
            (source.data ? "No saved source" : "Loading revision…")}
        </p>
      )}
      <small>
        Observed at L{point.line}
        {point.previous_observed_line
          ? " after L" + point.previous_observed_line
          : ""}
      </small>
    </section>
  );
}

export function Evidence({
  id,
  select,
  view,
}: {
  id: string;
  view: string;
  select: (id: string, seq: number) => void;
}) {
  const [picked, setBaseline] = useState<string | null>(null);
  const base = "/sessions/" + id;
  const tests = useQuery({
    enabled: view === "tests",
    queryKey: [base + "/tests"],
    queryFn: () => request<Test[]>(base + "/tests"),
  });
  const findings = useQuery({
    enabled: view !== "tests",
    queryKey: [base + "/findings"],
    queryFn: () => request<Finding[]>(base + "/findings"),
  });
  const available = useInfiniteQuery({
    enabled: view === "compare",
    queryKey: [base, "comparisons"],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) =>
      request<Page<Session & { related: boolean; earlier: boolean }>>(
        base + "/comparisons?cursor=" + pageParam,
        { signal },
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  const choices = available.data?.pages.flatMap((p) => p.items) ?? [];
  const previous = choices.find((r) => r.related && r.earlier);
  const baseline = picked ?? previous?.id ?? "";
  const chosen = choices.find((r) => r.id === baseline);
  const result = useQuery({
    queryKey: ["compare", baseline, id],
    enabled: view === "compare" && !!baseline,
    queryFn: ({ signal }) =>
      request<Comparison>(
        "/compare?baseline=" + baseline + "&candidate=" + id,
        { method: "POST", signal },
      ),
  });
  const diff = result.data;
  return (
    <section className="evidence">
      <h2>
        {view === "compare"
          ? "Compare recordings"
          : view === "tests"
            ? "Test results"
            : "Exception evidence"}
      </h2>
      {(tests.isFetching || findings.isFetching || available.isFetching) && (
        <p>Loading observations…</p>
      )}
      {view === "tests" && tests.data?.length === 0 && (
        <p>No pytest reports in this recording.</p>
      )}
      {view === "exceptions" && findings.data?.length === 0 && (
        <p>No recorded exceptions.</p>
      )}
      {tests.data?.map((t) => (
        <button
          key={t.phase + t.attempt}
          disabled={t.start_seq > t.end_seq}
          onClick={() => select(id, t.evidence?.seq ?? t.start_seq)}
        >
          {t.node_id} · attempt {t.attempt} · {t.phase} {t.outcome}
          {t.evidence && (
            <span>
              #{t.evidence.seq} · L{t.evidence.line} {t.evidence.assertion}{" "}
              {t.evidence.traceback
                .map(([path, line]) => path + " L" + line)
                .join(" → ")}
            </span>
          )}
        </button>
      ))}
      {findings.data?.map((f) => (
        <div key={f.seq}>
          <button onClick={() => select(id, f.seq)}>
            {f.exception} #{f.seq}
          </button>{" "}
          {f.likely_cause && (
            <p>
              Possible cause · {f.confidence} confidence · {f.likely_cause}
            </p>
          )}
          {f.warning}{" "}
          {f.candidates.map((c) => (
            <button
              key={c.name}
              disabled={!c.last_change}
              onClick={() => select(id, c.last_change)}
            >
              {c.name} #{c.last_change}
              {c.reason !== f.likely_cause && " · " + c.reason}
            </button>
          ))}
        </div>
      ))}
      {view === "compare" && (
        <label>
          Compare with{" "}
          <select
            value={baseline}
            onChange={(e) => setBaseline(e.target.value)}
          >
            <option value="">Choose baseline</option>
            {choices.map((s) => (
              <option key={s.id} value={s.id}>
                {s.id === previous?.id
                  ? "Previous run · "
                  : s.related
                    ? "Same file · "
                    : ""}
                {s.display_name ||
                  s.first_source ||
                  s.target_display ||
                  s.id.slice(0, 8)}{" "}
                · {s.status} · {new Date(s.created_at).toLocaleString()} ·{" "}
                {s.id.slice(0, 8)}
              </option>
            ))}
          </select>
        </label>
      )}
      {view === "compare" && (
        <>
          {available.hasNextPage && (
            <button
              disabled={available.isFetchingNextPage}
              onClick={() => available.fetchNextPage()}
            >
              Load older recordings
            </button>
          )}
          {available.isSuccess && !choices.length && (
            <p>
              No other completed or failed recordings yet. Record another run to
              compare execution.
            </p>
          )}
          {previous && picked === null && (
            <p>
              Showing the previous run with the same recorded file name and
              project label. Check the inputs before treating it as a baseline.
            </p>
          )}
          {chosen?.status === "failed" && (
            <p>
              Earlier run also failed. Differences are exploratory and cannot
              establish a passing baseline.
            </p>
          )}
          <GitHistory id={id} runs={choices} choose={setBaseline} />
        </>
      )}
      {result.isFetching && <p>Aligning observations…</p>}
      {(result.error || tests.error || findings.error || available.error) && (
        <p>Evidence unavailable</p>
      )}
      {diff && (
        <>
          <p>
            {diff.comparability} {diff.incompatible.join(", ")} · {diff.scope} ·{" "}
            {diff.warnings.join(" ")}
          </p>
          {diff.first_observed && (
            <p>
              First observed difference · {diff.first_observed.variable} at #
              {diff.first_observed.candidate.seq}
            </p>
          )}
          <strong>
            {diff.candidate_divergence
              ? "Candidate divergence in " +
                diff.candidate_divergence.variable +
                " · " +
                diff.confidence +
                " confidence"
              : "No supported candidate"}
          </strong>
          {diff.candidate_divergence?.baseline && (
            <>
              <div className="paired">
                <LinkedPoint
                  title="Baseline"
                  id={baseline}
                  point={diff.candidate_divergence.baseline}
                  select={select}
                />
                <LinkedPoint
                  title="Candidate"
                  id={id}
                  point={diff.candidate_divergence.candidate}
                  select={select}
                />
              </div>
              <p>
                Highlighted lines show previous observations when available. A
                change may have occurred inside a call or through another
                binding.
              </p>
            </>
          )}
          {Object.entries(diff.memory_peaks).map(([label, m]) => (
            <p key={label}>
              {label} · highest sampled RSS {m.sampled_rss_bytes ?? "unknown"}{" "}
              bytes · Python peak {m.python_peak_bytes} bytes
            </p>
          ))}
          {diff.performance_regressions.length > 0 && (
            <section>
              <h3>Possible slowdowns · ≥20% and ≥1 ms</h3>
              <p>{diff.performance_warning}</p>
              {diff.performance_regressions.map((t) => (
                <button
                  key={t.candidate_seq}
                  onClick={() => select(id, t.candidate_seq)}
                >
                  {t.function} +{(t.delta_ns / 1e6).toFixed(2)} ms
                </button>
              ))}
            </section>
          )}
          {diff.timing_changes.length > 0 && (
            <details>
              <summary>
                Observed timing changes · slowest increases first
              </summary>
              <p>{diff.performance_warning}</p>
              {diff.timing_changes.map((t) => (
                <div key={t.candidate_seq}>
                  {t.function}
                  <button onClick={() => select(baseline, t.baseline_seq)}>
                    Baseline #{t.baseline_seq} ·{" "}
                    {(t.baseline_ns / 1e6).toFixed(3)} ms
                  </button>
                  <button onClick={() => select(id, t.candidate_seq)}>
                    Candidate #{t.candidate_seq} ·{" "}
                    {(t.candidate_ns / 1e6).toFixed(3)} ms
                  </button>
                  {t.delta_ns > 0 ? "+" : ""}
                  {(t.delta_ns / 1e6).toFixed(3)} ms
                </div>
              ))}
            </details>
          )}
          {diff.differences.map((d) => (
            <div key={d.candidate.seq + d.variable}>
              {d.function} · {d.variable} ({d.kind})
              {d.baseline && (
                <button onClick={() => select(baseline, d.baseline!.seq)}>
                  Baseline #{d.baseline.seq} · L{d.baseline.line} ·{" "}
                  {label(d.baseline)}
                </button>
              )}
              <button onClick={() => select(id, d.candidate.seq)}>
                Candidate #{d.candidate.seq} · L{d.candidate.line} ·{" "}
                {label(d.candidate)}
              </button>
            </div>
          ))}
          {diff.structural_differences.length > 0 && (
            <details>
              <summary>
                Call, statement and outcome differences (
                {diff.structural_differences.length})
              </summary>
              {diff.structural_differences.map((s, i) => (
                <div key={i}>
                  {s.kind} {(s.candidate || s.baseline)?.event_type} ·{" "}
                  {(s.candidate || s.baseline)?.function}
                  {s.baseline?.seq && (
                    <button onClick={() => select(baseline, s.baseline!.seq!)}>
                      Baseline #{s.baseline.seq} {s.baseline.type_name}
                    </button>
                  )}
                  {s.candidate?.seq && (
                    <button onClick={() => select(id, s.candidate!.seq!)}>
                      Candidate #{s.candidate.seq} {s.candidate.type_name}
                    </button>
                  )}
                </div>
              ))}
            </details>
          )}
        </>
      )}
    </section>
  );
}
