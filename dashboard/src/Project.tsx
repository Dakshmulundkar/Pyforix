import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { request } from "./data";

type Settings = {
  directory: string;
  storage: string;
  mode: string;
  variables: boolean;
  source: boolean;
  globals: boolean;
  exists: boolean;
  events: number;
  budget: number;
  free: number;
  revision: string;
  overrides: string[];
};
const profiles = [
  [
    "private",
    "Calls only",
    "Calls, returns and exceptions. No local values or code.",
  ],
  [
    "standard",
    "Variables",
    "Line history and masked local values. Source off.",
  ],
  [
    "source",
    "Reviewed source",
    "Variables and masked Python code. Review files first.",
  ],
];
export function Project({ intro = false }: { intro?: boolean }) {
  const query = useQuery({
    queryKey: ["project"],
    queryFn: () => request<Settings>("/project"),
    retry: false,
    refetchOnWindowFocus: false,
  });
  const [skip, dismiss] = useState(false);
  const [message, say] = useState("");
  if (intro && (skip || !query.data || query.data.exists)) return null;
  if (!query.data)
    return (
      <p>
        {query.error
          ? "Cannot read project settings. Check pyforix.toml and folder permissions."
          : "Reading project settings…"}
      </p>
    );
  return (
    <section className="projectCard">
      {intro && (
        <button style={{ float: "right" }} onClick={() => dismiss(true)}>
          Skip
        </button>
      )}
      <h2>{intro ? "Before your next recording" : "Capture preferences"}</h2>
      {message && <p role="status">{message}</p>}
      <Profiles
        key={query.data.revision}
        config={query.data}
        saved={() => {
          say("Saved for future runs. Existing recordings are unchanged.");
          void query.refetch();
        }}
      />
    </section>
  );
}
function Profiles({
  config: c,
  saved,
}: {
  config: Settings;
  saved: () => void;
}) {
  const [profile, set] = useState("");
  const [events, limit] = useState(c.events);
  const [budget, cap] = useState(c.budget);
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  async function save() {
    wait(true);
    fail("");
    try {
      await request("/project", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ profile, revision: c.revision, events, budget }),
      });
      saved();
    } catch {
      fail(
        "Could not save. Reload and check permissions, environment overrides or other edits.",
      );
    } finally {
      wait(false);
    }
  }
  return (
    <>
      <p>
        Project <code>{c.directory}</code> · {c.mode} · locals{" "}
        {c.variables ? "on" : "off"} · source {c.source ? "on" : "off"} ·
        globals {c.globals ? "on" : "off"}
      </p>
      <p>
        Stored in <code>{c.storage}</code> · {(c.free / 2 ** 30).toFixed(1)} GiB
        free. Delete recordings from the library.
      </p>
      {c.overrides.length > 0 && (
        <p>
          Environment overrides {c.overrides.join(", ")}. CLI options take
          priority.
        </p>
      )}
      <div className="profiles">
        {profiles.map(([key, title, description]) => (
          <button
            key={key}
            aria-pressed={key === profile}
            onClick={() => set(key)}
          >
            <strong>{title}</strong>
            <span>{description}</span>
          </button>
        ))}
      </div>
      <p>
        All profiles disable globals. Masking can miss secrets. Target programs
        and callbacks can access the network.
      </p>
      <div className="limits">
        <label>
          Event limit{" "}
          <input
            type="number"
            min="1"
            max="1000000"
            value={events}
            onChange={(e) => limit(Number(e.target.value))}
          />
        </label>
        <label>
          Session bytes{" "}
          <input
            type="number"
            min="524288"
            max={2 ** 30}
            value={budget}
            onChange={(e) => cap(Number(e.target.value))}
          />
        </label>
        <button
          className="primary"
          disabled={
            !profile ||
            busy ||
            budget > c.free ||
            budget < 524288 ||
            budget > 2 ** 30 ||
            events < 1 ||
            events > 1000000
          }
          onClick={save}
        >
          Save to pyforix.toml
        </button>
      </div>
      {budget > c.free && <p>Budget exceeds free space.</p>}
      {error && <p role="alert">{error}</p>}
    </>
  );
}
