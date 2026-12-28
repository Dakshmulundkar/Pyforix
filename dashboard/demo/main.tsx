import { useState } from "react";
import { createRoot } from "react-dom/client";
import data from "../../demo/manifest.json";
import "../src/style.css";
function Demo() {
  const [key, choose] = useState(0);
  const [index, move] = useState(0);
  const s = data.sessions[key];
  const r = s.events[index];
  const nextFailure = s.events.findIndex((e) => e.event_type === "EXCEPTION");
  const tax = data.tax;
  const sample = [...s.samples].reverse().find((p) => p.seq <= r.seq);
  const maxRSS = Math.max(1, ...s.samples.map((p) => p.rss_bytes));
  return (
    <>
      <header>
        PyForix <small>Read-only demo</small>
        <a href="https://github.com/Dakshmulundkar/Pyforix" rel="noreferrer">
          GitHub
        </a>
      </header>
      <div className="library">
        <small>Python execution forensics</small>
        <h1>Every failure has a history.</h1>
        <p>
          Step through real recordings of small example programs. Each line
          observation shows values before execution. The examples run during the
          build. This page has no Python runner or upload service.
        </p>
        <label>
          Example{" "}
          <select
            value={key}
            onChange={(e) => {
              choose(+e.target.value);
              move(0);
            }}
          >
            {data.sessions.map((session, i) => (
              <option key={i} value={i}>
                {session.title}
              </option>
            ))}
          </select>
        </label>
        <div className="controls">
          <button disabled={!index} onClick={() => move(index - 1)}>
            Back
          </button>
          <input
            aria-label="Event"
            type="range"
            min={0}
            max={s.events.length - 1}
            value={index}
            onChange={(e) => move(+e.target.value)}
          />
          <button
            disabled={index === s.events.length - 1}
            onClick={() => move(index + 1)}
          >
            Next
          </button>
          {nextFailure >= 0 && (
            <button className="failed" onClick={() => move(nextFailure)}>
              Jump to exception
            </button>
          )}
        </div>
        <section>
          <h2>
            {s.file} · #{r.seq} · {r.phase} {r.type_name}
          </h2>
          <pre>
            {s.source.split("\n").map((line, i) => (
              <div key={i} className={r.line === i + 1 ? "current" : ""}>
                {i + 1} {line}
              </div>
            ))}
          </pre>
          <h2>{r.function_name} · numeric locals</h2>
          <pre>{JSON.stringify(r.values, null, 2)}</pre>
        </section>
        <h2>Recorded memory · event #{r.seq}</h2>
        {sample && (
          <p>
            RSS {sample.rss_bytes.toLocaleString()} bytes · Python allocations{" "}
            {sample.python_current_bytes.toLocaleString()} bytes · Python peak{" "}
            {sample.python_peak_bytes.toLocaleString()} bytes
          </p>
        )}
        <div style={{ display: "flex", alignItems: "end", height: 90, gap: 4 }}>
          {s.samples.map((p) => (
            <button
              key={p.seq}
              style={{
                flex: 1,
                minWidth: 0,
                padding: 0,
                height: (90 * p.rss_bytes) / maxRSS,
                background: p.seq === sample?.seq ? "#54e3cf" : "#586bc4",
              }}
              title={p.rss_bytes + " bytes"}
              aria-label={"RSS event " + p.seq}
              onClick={() => move(s.events.findIndex((e) => e.seq === p.seq))}
            />
          ))}
        </div>
        <p>
          Select a bar to inspect that observation. Each bar shows process RSS
          including tracing overhead. Growth alone cannot establish a leak.
        </p>
        <h2>Observed tax divergence</h2>
        <p>
          The rate changed between the two runs. Inspect the aligned
          observations to see the first recorded difference in this calculation.
        </p>
        <button
          onClick={() => {
            choose(2);
            move(tax.baseline.seq - 1);
          }}
        >
          Baseline · {tax.baseline.scalar_number}
        </button>
        <button
          onClick={() => {
            choose(3);
            move(tax.candidate.seq - 1);
          }}
        >
          Candidate · {tax.candidate.scalar_number}
        </button>
        <h2>Run locally · Python 3.12 or 3.13</h2>
        <pre>
          {
            "python -m pip install ./pyforix-0.1.0.dev0-py3-none-any.whl\npyforix record app.py --memory\npyforix dashboard"
          }
        </pre>
        <p>
          Use the local development wheel. Run only trusted programs. Locals may
          contain secrets. Source text requires explicit opt-in.
        </p>
        <details>
          <summary>Investigation guide</summary>
          <p>
            Choose Withdrawal and jump to the exception. Step back to inspect
            the second deduction. Compare the two tax runs using the buttons
            above. Historical navigation never reverses external side effects.
          </p>
          <pre>
            {
              "pytest --pyforix --pyforix-failures-only\npyforix sessions list\npyforix analyze SESSION_ID\npyforix compare GOOD_ID BAD_ID"
            }
          </pre>
        </details>
      </div>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Demo />);
