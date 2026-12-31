import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Page, Session, request, Snapshot } from "./data";

type Watch = { frame: string; name: string };
type Prefs = { pins: number[]; watches: Watch[]; baseline: string | null };
type Point = {
  seq: number;
  line: number | null;
  value: string | null;
  operation: string;
};
type Finding = {
  points: Point[];
  baseline?: Point[];
  issues: string[];
  matches?: boolean | null;
  first: number | null;
  last_match: number | null;
};

export function usePreferences(base: string) {
  const path = base + "/preferences";
  const cache = useQueryClient();
  const query = useQuery({
    queryKey: [path],
    queryFn: () => request<Prefs>(path),
    retry: false,
  });
  const prefs = query.data ?? { pins: [], watches: [], baseline: null };
  const [error, fail] = useState("");
  const [saving, wait] = useState(false);
  async function save(change: Partial<Prefs>) {
    if (saving || !query.data) return;
    wait(true);
    try {
      const next = await request<Prefs>(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...prefs, ...change }),
      });
      cache.setQueryData([path], next);
      fail("");
    } catch {
      fail("Could not save preferences. Check permissions and limits.");
    } finally {
      wait(false);
    }
  }
  return {
    ...prefs,
    save,
    error: error || query.error?.message,
    busy: saving || !query.data,
  };
}
type Local = ReturnType<typeof usePreferences>;
export function Watches({ local, state }: { local: Local; state: Snapshot }) {
  return (
    <>
      {local.watches.map(({ frame, name }, i) => {
        const active = state.frames[frame];
        const v = active?.locals[name];
        return (
          <div className="watchRow" key={frame + name}>
            <code>
              {frame} · {name}
            </code>
            <strong>
              {!active
                ? "Out of scope"
                : !v
                  ? active.quality === "complete"
                    ? "Absent"
                    : "Unknown"
                  : (JSON.stringify(v.value) ?? v.type)}
            </strong>
            <button
              aria-label={"Remove watch " + name}
              disabled={local.busy}
              onClick={() =>
                local.save({ watches: local.watches.filter((_, j) => i !== j) })
              }
            >
              ×
            </button>
          </div>
        );
      })}
    </>
  );
}

export function Trail({
  base,
  frame,
  name,
  seq,
  jump,
  local,
}: Watch & {
  base: string;
  seq: number;
  jump: (n: number) => void;
  local: Local;
}) {
  const [expected, set] = useState("");
  const [target, apply] = useState("");
  const { baseline } = local;
  const { data, error } = useQuery({
    queryKey: ["trail", base, frame, name, baseline, target],
    queryFn: () =>
      request<Finding>(base + "/explain", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          frame,
          name,
          baseline,
          expected: target || null,
        }),
      }),
    retry: false,
  });
  const runs = useQuery({
    queryKey: ["completed", base],
    queryFn: () =>
      request<Page<Session>>("/sessions?status=completed&limit=100"),
  });
  const points = data?.points ?? [];
  const prev = [...points].reverse().find((p) => p.seq < seq);
  const next = points.find((p) => p.seq > seq);
  const pinned = local.watches.some(
    (w) => w.name === name && w.frame === frame,
  );
  return (
    <div className="valueTrail">
      <div>
        <button disabled={!prev} onClick={() => prev && jump(prev.seq)}>
          ← Previous
        </button>
        <button disabled={!next} onClick={() => next && jump(next.seq)}>
          Next →
        </button>
        <button
          disabled={local.busy || (!pinned && local.watches.length >= 24)}
          aria-pressed={pinned}
          onClick={() =>
            local.save({
              watches: pinned
                ? local.watches.filter(
                    (w) => w.name !== name || w.frame !== frame,
                  )
                : [...local.watches, { frame, name }],
            })
          }
        >
          {pinned ? "Unwatch" : "Watch"}
        </button>
      </div>
      <strong>Explain final value · {frame}</strong>
      <select
        aria-label="Trusted baseline"
        disabled={local.busy}
        value={baseline || ""}
        onChange={(e) => local.save({ baseline: e.target.value || null })}
      >
        <option value="">Select a trusted pass…</option>
        {runs.data?.items
          .filter((s) => !base.endsWith(s.id))
          .map((s) => (
            <option key={s.id} value={s.id}>
              {s.display_name || s.first_source || s.target_display} ·{" "}
              {s.id.slice(0, 8)}
            </option>
          ))}
      </select>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          apply(expected.trim());
        }}
      >
        <input
          maxLength={64}
          placeholder="Expected number or bool"
          aria-label="Expected value"
          value={expected}
          onChange={(e) => set(e.target.value)}
        />
        <button type="submit">Check</button>
      </form>
      {error && (
        <p>
          Check baseline availability and expected number, true, false or null.
        </p>
      )}
      {data && (
        <>
          {typeof data.matches === "boolean" && (
            <strong>
              Final observation {data.matches ? "matches" : "differs from"}{" "}
              {target}
            </strong>
          )}
          {data.issues.map((issue) => (
            <p key={issue}>{issue}</p>
          ))}
          {data.baseline && (
            <p>Aligned by change order. Unrecorded inputs may differ.</p>
          )}
          {points.map((p, i) => (
            <button
              className="changePoint"
              key={p.seq}
              onClick={() => jump(p.seq)}
              aria-current={p.seq === seq}
            >
              <span>
                #{p.seq} {p.line ? "after L" + p.line : "entry"}
              </span>
              <b>→ {p.value ?? p.operation}</b>
              {data.baseline && (
                <span>vs {data.baseline[i]?.value ?? "—"}</span>
              )}
              {p.seq === data.first && <em>First difference</em>}
              {p.seq === data.last_match && <em>Last match</em>}
            </button>
          ))}
        </>
      )}
    </div>
  );
}
