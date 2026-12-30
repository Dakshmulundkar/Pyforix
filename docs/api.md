# Local HTTP interface

Start the packaged server with `pyforix dashboard --host 127.0.0.1 --port 8000`. Use the generated launch file in a private browser profile. All endpoints below are relative to /api/v1. No API is included in the static demonstration.

Session details include `last_observation_seq`, the last event with a frame, or null when none was recorded. Playback stops there. The stored `last_committed_seq` can also include a closing marker.

## Trust and errors

The browser removes the fragment from history, then sends its one-time value in X-Ticket to POST /bootstrap. Keep the ticket out of query strings and logs. Successful exchange returns 204 and sets an HttpOnly SameSite=Strict cookie scoped to /api/v1. Other endpoints require that cookie. Changing methods require the exact Origin and X-Pyforix header set to 1. The server rejects foreign hosts and origins. Loopback HTTP does not provide transport protection against a compromised machine.

Errors use a nested error object with code, message and request_id. A 401 indicates a missing session cookie. A 403 indicates origin, host, header or ticket rejection. A 409 identifies an unavailable state or missing confirmation. A 413 rejects an oversized or streamed body. Check input and budgets after a 422. Never retry a failed deletion automatically.

## Reads and operations

| Method and route | Inputs and meaning |
|---|---|
| GET /health | Installed version |
| GET /sessions | Page of local sessions. Includes first_source, the first stored relative source path if available. Optional status filter. |
| GET /sessions/{id} | Quality counters, redacted options, duration_ns, frame observations and source counts |
| PATCH /sessions/{id} | JSON display_name up to 80 characters and notes up to 2000 |
| DELETE /sessions/{id} | Explicit confirm=true on a finalized session |
| GET /sessions/{id}/events | Page of committed events, optional from_seq (inclusive), frame_id, thread_id, task_id, test, event_type, source_id and line filters. The cursor is relative to the filtered result. |
| GET /sessions/{id}/events/{seq} | A committed observation or marker |
| GET /sessions/{id}/state | Required seq. Frame map and stack of frame IDs from root to selected invocation |
| GET /sessions/{id}/sources/{source_id} | Recorded relative path and masked source if available |
| GET /sessions/{id}/variables | Page of frame and name pairs, optional case-sensitive search |
| GET /sessions/{id}/variables/history | Page of projections for frame_id and name. Optional inclusive from_seq and to_seq |
| GET /sessions/{id}/exceptions | Page of observed types and sanitized traceback locations |
| GET /sessions/{id}/tests | Serial pytest phase summary with attempt and available failure evidence |
| GET /sessions/{id}/findings or POST /sessions/{id}/analyze | Up to 100 recent exception observations and candidate explanations |
| GET /sessions/{id}/metrics | Invocation tree, observed edges, timing, lanes, memory samples and explicit predicate findings |
| GET /sessions/{id}/threads | Optional thread_id and task_id |
| GET /sessions/{id}/call-graph | Optional max_nodes from 1 to 1000 |
| GET /sessions/{id}/memory | Optional from_seq and to_seq. Up to 1000 sampled points, GC totals and session-wide allocation sites |
| POST /sessions/{id}/query | JSON expression and optional cursor. See [query examples](sdk.md) |
| POST /compare | Query parameters baseline and candidate, optional matching test |
| GET /sessions/{id}/export | Sanitized JSON for bounded synchronous sessions |
| POST /imports | Raw body of a sanitized JSON export. Returns a fresh session ID |

Page endpoints take an integer offset cursor starting at zero and a limit from 1 to 1000, default 100. Read items, has_more and next_cursor. During flight eviction an offset can move, so refresh the session before continuing. Finalized recordings are stable. Queries use their own result budget and cursor. Long-running jobs and live WebSocket playback are unavailable.

## Investigation

- GET `/sessions?search=term` matches session metadata, notes, release and trace context, and the latest exception before pagination. GET `/issues` returns groups with a total and up to 20 recent sessions each.
- GET `/sessions/{id}/origins?frame=f2&name=balance&seq=9` returns bounded assignment evidence. A parent is a zero-based index into the result.
- POST `/sessions/{id}/breakpoint` accepts `{"condition":"line = 8","seq":1,"reverse":false}`. The items list contains zero or one match strictly beyond the starting event in the requested direction.
- Findings include a possible cause and origin evidence. Comparison includes up to 50 possible performance regressions. Session context is optional and remains local.

## Interpreting evidence

LINE means before execution. A later observation can see effects from other calls or threads. EXCEPTION records an observation, including handled exceptions. SESSION_END has no frame state. Compare the session outcome and pytest phase results before treating an exception as a failure. Confidence describes available evidence only. Review differing target inputs, revisions, dependency locks, environment and missing data before drawing conclusions.
