# Architecture and trust boundaries

```mermaid
flowchart LR
  Launch[CLI child / SDK / opt-in pytest] --> Trace[Scoped CPython trace]
  Trace --> Capture[Exact built-ins and redaction]
  Capture --> Queue[Bounded immutable queue]
  Queue --> Writer[SQLite writer]
  Writer --> DB[(Session database)]
  DB --> Replay[Read-only reconstruction]
  Replay --> CLI
  Replay --> API[Authenticated local FastAPI]
  API --> Web[Offline React client]
  DB --> Findings[Comparison, profiles and evidence]
  Findings --> CLI
  Findings --> API
  Findings --> Demo[Reviewed static demo build]
```

The recorder executes intentionally selected trusted Python. Inspection reads historical observations. It never changes past state or undoes I/O. Calls are scoped to canonical project paths. A direct filtered parent leaves a boundary. Each frame keeps its last observed snapshot. The next callback may observe a mutation caused by a different function. An exception event by itself does not imply failure.

See [SQLite design](adr/0002-storage.md) for transactional guarantees and [state format](trace-format.md) for quality. Migration 002 adds phase reports, findings and memory. Migration 003 adds task identity and flight discard counts. Migration 004 adds shutdown GC counters and per-line allocation differences. The initial manifest envelope has its own version independent of schema_meta. Readers support earlier versions for core events. A session can also carry local annotations.

The launch page passes a one-time ticket via a fragment, immediately removed by the client. The API exchanges it for an HttpOnly SameSite cookie. Exact Host, Origin and a custom header guard mutations. No CORS grant, no arbitrary run endpoint, no SQL supplied by clients. Launchers and private browser profiles are sensitive. Other local code and the OS account are trusted. Stop the server after use.

The static demo has a separate entry, explicit example set and embedded allowlisted scalar projections. Only demo/dist is a deployment candidate. It has no API, recording engine or network dependency. Build and review locally. Public deployment requires separate approval.
