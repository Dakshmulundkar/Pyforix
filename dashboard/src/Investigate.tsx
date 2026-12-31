import { useState, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { request, Page, Row } from "./data";

type Group = {
  fingerprint: string;
  project?: string;
  exception: string;
  file: string;
  line: number;
  count: number;
  first_seen: string;
  last_seen: string;
};
export function Issues({ choose }: { choose: (term: string) => void }) {
  const [open, setOpen] = useState(false);
  const [cursor, page] = useState(0);
  const path = "/issues?limit=12&cursor=" + cursor;
  const result = useQuery({
    queryKey: [path],
    queryFn: ({ signal }) => request<Page<Group>>(path, { signal }),
    enabled: open,
    staleTime: 0,
  });
  return (
    <details className="issues" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>Exception groups</summary>
      <p>
        Latest exception per recording, grouped by type, file, function and
        line. Includes handled exceptions.
      </p>
      {result.error?.message}
      {result.data?.items.length === 0 && "No recorded exceptions"}
      {result.data?.items.map((g) => (
        <button
          key={(g.project || "") + "/" + g.fingerprint}
          onClick={() => choose(g.fingerprint)}
        >
          <strong>
            {g.project && g.project + " · "}
            {g.count} × {g.exception}
          </strong>{" "}
          {g.file} · L{g.line} · {g.first_seen?.slice(0, 10)} →{" "}
          {g.last_seen?.slice(0, 10)}
        </button>
      ))}
      {cursor > 0 && (
        <button onClick={() => page(cursor - 12)}>Previous groups</button>
      )}
      {result.data?.has_more && (
        <button onClick={() => page(cursor + 12)}>More groups</button>
      )}
    </details>
  );
}

export function Breakpoint({
  base,
  seq,
  start,
  stop,
}: {
  base: string;
  seq: number;
  start: (target: number, run: boolean) => void;
  stop: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [condition, set] = useState("");
  const [message, note] = useState("");
  const [busy, wait] = useState(false);
  const pending = useRef<AbortController | null>(null);
  async function seek(reverse: boolean, run = false) {
    const controller = new AbortController();
    pending.current = controller;
    wait(true);
    note("");
    try {
      const result = await request<Page<Row>>(base + "/breakpoint", {
        method: "POST",
        signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ condition, seq, reverse }),
      });
      if (controller.signal.aborted || !dialog.current?.open) return;
      const hit = result.items[0];
      if (!hit) {
        note("No further match in this direction.");
        return;
      }
      dialog.current.close();
      start(hit.seq, run);
    } catch {
      if (!controller.signal.aborted)
        note("Check the condition or narrow its scope.");
    } finally {
      if (pending.current === controller) wait(false);
    }
  }
  return (
    <>
      <button
        onClick={() => {
          stop();
          note("");
          dialog.current?.showModal();
        }}
      >
        Breakpoint
      </button>
      <dialog
        ref={dialog}
        aria-label="Historical breakpoint"
        onClose={() => pending.current?.abort()}
      >
        <form
          className="breakpoint"
          onSubmit={(e) => {
            e.preventDefault();
            void seek(false);
          }}
        >
          <h2>
            Historical breakpoint{" "}
            <button type="button" onClick={() => dialog.current?.close()}>
              Close
            </button>
          </h2>
          <p>
            Search from #{seq}. Value conditions match recorded binding changes.
          </p>
          <input
            aria-label="Breakpoint condition"
            autoFocus
            maxLength={950}
            placeholder={'variable = "balance" AND value < 8000'}
            value={condition}
            onChange={(e) => set(e.target.value)}
          />
          <small>
            Try <code>line = 8</code> or <code>event = "EXCEPTION"</code>.
          </small>
          <div role="status">{message}</div>
          <fieldset disabled={busy || !condition.trim()}>
            <button type="button" onClick={() => void seek(true)}>
              Previous match
            </button>
            <button>Next match</button>
            <button
              type="button"
              className="primary"
              onClick={() => void seek(false, true)}
            >
              Play to match
            </button>
          </fieldset>
        </form>
      </dialog>
    </>
  );
}
