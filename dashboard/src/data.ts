export type Session = {
  context?: Record<string, string>;
  id: string;
  status: string;
  created_at: string;
  target_display?: string;
  first_source?: string | null;
  mode: string;
  python_version: string;
  last_committed_seq: number;
  discarded_events?: number;
  display_name?: string;
  notes?: string;
  reason: string | null;
  partial_count: number;
  gap_count: number;
  duration_ns?: number;
  dropped_events: number;
  truncated_count: number;
  observations?: number;
  last_observation_seq?: number | null;
  source_files?: { source_id: number; relative_path: string; seq: number }[];
  experiment?: {
    attempts: {
      attempt: number;
      seed: string;
      outcome: string;
      session?: string;
    }[];
    clusters: {
      comparability: string;
      binding: string[];
      failed_attempts: number[];
    }[];
    warning: string;
  };
  source_count?: number;
  saved_sources?: number;
  database_bytes?: number;
  queue_peak?: number;
  backpressure_count?: number;
  config_json: string;
};
export type Row = {
  seq: number;
  event_type: string;
  frame_id: string;
  line: number;
  function_name: string;
  relative_path: string;
  elapsed_ns: number;
  checkpoint?: number;
  capture_status: string;
  type_name?: string;
};
export type Frame = {
  function: string;
  line: number;
  source_id: number;
  quality: string;
  locals: Record<string, { type: string; value?: unknown }>;
};
export type Snapshot = Row & {
  stack: string[];
  frames: Record<string, Frame>;
  phase: string;
  previous_observed_line: number;
};
export type Page<T> = {
  items: T[];
  next_cursor: number | null;
  has_more: boolean;
};
export const api = "/api/v1";
// Lay out the visible forest only. A filtered parent can be outside the page.
export function layoutCalls(calls: { id: string; parent_id?: string }[]) {
  const positions = new Map<string, { x: number; y: number }>();
  const ids = new Set(calls.map((c) => c.id));
  const children = new Map<string, string[]>();
  for (const c of calls) {
    const parent = c.parent_id || "";
    if (!children.has(parent)) children.set(parent, []);
    children.get(parent)!.push(c.id);
  }
  let row = 0;
  function place(id: string, depth: number) {
    if (positions.has(id)) return;
    const point = { x: depth * 234, y: 0 };
    positions.set(id, point);
    const start = row;
    for (const child of children.get(id) || []) place(child, depth + 1);
    if (row === start) row++;
    point.y = (start + row - 1) * 46;
  }
  for (const c of calls)
    if (!c.parent_id || !ids.has(c.parent_id)) place(c.id, 0);
  for (const c of calls) place(c.id, 0);
  return positions;
}
export async function request<T>(
  path: string,
  opts: RequestInit = {},
): Promise<T> {
  const res = await fetch(api + path, {
    ...opts,
    headers: { "X-Pyforix": "1", ...opts.headers },
  });
  if (!res.ok)
    throw Error(
      (await res.json().catch(() => null))?.error?.message ?? "Request failed",
    );
  return res.status === 204 ? (undefined as T) : await res.json();
}
export function bounded(n: number, max: number) {
  return Math.max(1, Math.min(max, Math.floor(n)));
}
export function changed(before: Frame | undefined, after: Frame, key: string) {
  return (
    !!before &&
    JSON.stringify(before.locals[key]) !== JSON.stringify(after.locals[key])
  );
}
