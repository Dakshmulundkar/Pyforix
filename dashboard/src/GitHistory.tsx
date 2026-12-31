import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { request, Session } from "./data";

export function GitHistory({
  id,
  runs,
  choose,
}: {
  id: string;
  runs: Session[];
  choose: (baseline: string) => void;
}) {
  const [revision, setRevision] = useState("");
  const history = useQuery({
    queryKey: ["git"],
    queryFn: ({ signal }) =>
      request<{ file?: string; revisions: Record<string, string> }>("/git", {
        signal,
      }),
    staleTime: Infinity,
  });
  const diff = useQuery({
    queryKey: ["git", id, revision],
    enabled: !!revision,
    retry: false,
    queryFn: ({ signal }) =>
      request<{ lines: string[] }>("/sessions/" + id + "/git/" + revision, {
        signal,
      }),
  });
  const matches = runs.filter(
    (s) =>
      s.id !== id && s.status === "completed" && s.context?.commit === revision,
  );
  return (
    <details className="gitHistory">
      <summary>
        Local Git history {history.data?.file && " · " + history.data.file}
      </summary>
      {history.data?.file ? (
        <>
          <p>
            Compare a masked Git revision with the saved source. Matching
            filenames can belong to different projects. Check the file and
            inputs before choosing a baseline.
          </p>
          <select
            aria-label="Local Git revision"
            value={revision}
            onChange={(e) => setRevision(e.target.value)}
          >
            <option value="">Choose a revision…</option>
            {Object.entries(history.data.revisions).map(([hash, date]) => (
              <option key={hash} value={hash}>
                {date} · {hash.slice(0, 12)}
              </option>
            ))}
          </select>
          {diff.isFetching && <p>Reading local history…</p>}
          {diff.error && (
            <p>
              Could not compare. Use one recorded copy of the selected file with
              source capture enabled and a locally available revision under 16
              KiB.
            </p>
          )}
          {diff.data &&
            (diff.data.lines.length ? (
              <pre aria-label="Masked Python diff">
                {diff.data.lines.map((l, i) => (
                  <span
                    key={i}
                    className={
                      l.startsWith("+")
                        ? "added"
                        : l.startsWith("-")
                          ? "removed"
                          : ""
                    }
                  >
                    {l + "\n"}
                  </span>
                ))}
              </pre>
            ) : (
              <p>No changes visible in the masked source.</p>
            ))}
          {revision && (
            <p>
              {matches.length
                ? "Completed recordings tagged with this commit"
                : "No matching completed run on this page. Git stores code. Historical values require a recording."}
            </p>
          )}
          {matches.map((r) => (
            <button key={r.id} onClick={() => choose(r.id)}>
              Compare execution ·{" "}
              {r.display_name || r.first_source || r.id.slice(0, 8)} ·{" "}
              {new Date(r.created_at).toLocaleString()}
            </button>
          ))}
        </>
      ) : (
        <>
          <p>
            Allow one tracked Python file when starting the dashboard. Only
            existing local commits are read. No checkout or execution.
          </p>
          <pre>pyforix dashboard --git-file app.py</pre>
          <p>
            To tag an unchanged script and save masked code for future
            comparisons
          </p>
          <pre>pyforix record --source --git app.py</pre>
        </>
      )}
    </details>
  );
}
