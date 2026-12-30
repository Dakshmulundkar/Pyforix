# Python SDK

## Request recording

These experimental adapters use the Python standard library and the host application's installed framework. The default samples 1% of requests, traces calls, returns and exceptions under the chosen root, and captures neither locals nor source. Set the sample rate to 1 for local testing. A sampled request creates a private on-disk recording. By default PyForix keeps uncaught failures, HTTP 5xx responses and selected exception triggers, and attempts to delete ordinary successful sessions. A crash, lock or disk failure can leave files behind.

```python
from pathlib import Path
from pyforix.integrations.web import Monitor

monitor = Monitor(
    Path(__file__).resolve().parent,
    sample_rate=1.0,
    window=500,
    max_events=5000,
    max_seconds=10,
    exceptions=("ZeroDivisionError",),
)
```

Choose the wrapper for your application.

- **FastAPI** — expose `application = monitor.fastapi(app)` as the ASGI entry point. Only HTTP scopes run under the recorder. The request task is isolated from other tasks. Worker threads, child tasks and sync handlers dispatched to a pool are outside this scope.
- **Flask** — set `app.wsgi_app = monitor.flask(app.wsgi_app)` after creating the app. The wrapper ends when the WSGI callable returns, before streamed response iteration.
- **Django** — define `record_request = monitor.django` in a module and include its dotted path, for example `"shop.monitoring.record_request"`, in `MIDDLEWARE`. This is synchronous middleware. Put it near the application to observe the response status.

The first matching exception freezes the retained window, even if handled. Unselected caught exceptions alone do not keep successful requests. Set `keep_success=True` for comparative samples. The rolling buffer expires whole checkpoint segments and can retain fewer events than requested. The event and time limits stop capture even if a later failure occurs. The adapter uses a 16 MiB per-session budget and 64 queued observations. The sampler cannot recover an unsampled failure. A busy trace or profile hook skips capture. Inspect `monitor.skipped` and `monitor.errors` locally. Storage initialization and finalization are synchronous and can block an event loop. Measure latency and throughput against a representative workload before considering production use.

### Release and trace correlation

Set labels in the recording process. This also works with script recordings.

```powershell
$env:PYFORIX_RELEASE = "checkout-1.8.0"
$env:PYFORIX_COMMIT = git rev-parse HEAD
$env:PYFORIX_OTEL = "1"
```

Use a short, non-sensitive release label and a 7–64 digit hexadecimal revision. Invalid labels are skipped. With correlation enabled, start an OpenTelemetry span **before** entering the recorder, or place the tracing middleware outside the recording middleware. PyForix reads the active trace and span IDs at entry. It does not install an SDK, export spans, read baggage or propagate headers. Find the identifiers under Run context and search for them in Recordings. The environment supplies the revision, so verify the checkout separately.

### Alerts

Pass an alert policy to the monitor to receive failure and optional latency notifications.

```python
from pyforix.integrations.alerts import Alerts

policy = Alerts(lambda event: print(event.reason, event.fingerprint),
                cooldown=60, slow_ms=750)
monitor = Monitor(".", sample_rate=0.01, alerts=policy)
```

For approved external delivery, replace the callback with `webhook(trusted_https_url)` from the same module. No destination is configured by default. The JSON POST contains only the product, reason and optional fingerprint. The sender uses a three-second socket timeout, refuses redirects and never retries. One background delivery may run at a time per policy. Cooldown is per reason. Delivery is best effort, including at shutdown. Check `policy.dropped` and `policy.errors`. Latency measures sampled handler time including trace overhead and excludes recorder setup and teardown.

## Local recordings

```python
from pyforix import Recorder, trace


def total(amount):
    return amount + 1


with Recorder(root=".", mode="standard", include=["*.py"]) as recording:
    total(10)
print(recording.session_id)


@trace
def count(values):
    return len(values)


with Recorder(capture_variables=True, memory_profiling=True) as recording:
    count([1, 2, 3])
```

By default PyForix observes new in-scope calls on the invoking thread. Pass threads=True to include newly started Python threads. Set capture_globals=True only after reviewing project data. Nesting, reuse, conflicting hooks and suspended decorators are rejected. Standard uses configured limits. Lightweight skips line/locals. Deep increases default depth and frame sizes. Mode and event limits accept PYFORIX_MODE and PYFORIX_MAX_EVENTS over TOML, before explicit options.

Use pyforix sessions list, sessions show UUID, inspect UUID --event 7 [--step back|next|over|exception|frame-back|frame-next|thread-back|thread-next|line-back|line-next], history UUID f2 balance and sessions delete UUID. Export UUID with pyforix export UUID --output run.json then pyforix import run.json. Only finalized synchronous sessions within 8 MiB and 10000 observations. This lossy view keeps numeric, boolean and null bindings. Text and containers become redacted. Source and traceback content are omitted. Review names, paths and numbers manually. Checksums detect alteration but do not authenticate senders.

The public options `capture_variables` and `memory_profiling` map to `capture_locals` and `memory`. Use one spelling per setting. The bare decorator and `@trace(mode="lightweight")` both work. Calls decorated with trace inside a PyForix recording use the enclosing recorder's scope and settings. Put the decorated function inside the selected project root. Use a fresh context for each independent recording.

## Test capture and alignment

Run `pytest --pyforix` with optional --pyforix-failures-only, --pyforix-output HOME or --pyforix-mode. For environments with plugin autoload disabled, use `python -m pytest -p pyforix.integrations.pytest_plugin --pyforix`. Serial tests only. Parameter suffixes and sensitive test IDs are masked. Comparison rejects those identities because different inputs could share the same mask. Staging under the local home allows promotion on a failed setup, call or teardown. The database includes phase outcome and observed exception types. When source capture is enabled, a safe assertion line from the masked view and its location can appear in the evidence panel. Raw failure messages, arbitrary logs and pytest rewriting temporaries are omitted.

Use `pyforix analyze SESSION` and `pyforix compare BASELINE CANDIDATE`. The comparison is bounded and approximate. It matches call contexts and binding occurrences, treating a single source as the entry across revisions. It compares numeric or null projections, deletions and known complete frozen values. An 8 MiB per-side decode budget bounds comparisons of nonprojected values, which stay private. References and incomplete subgraphs are skipped. Structural differences use call, return, exception, invariant and normalized sanitized statement occurrences. An additional candidate observation may link to the preceding baseline binding. With capture_source enabled, up to 128 references in the most recent observed exception, observed assignments and direct call returns are followed in the sanitized view. A candidate is a lead only. The latest observed exception can be caught. Missing source falls back to low-confidence occurrence context. The comparison checks interpreter, recorder, runtime flags, mode, filter digest, capture settings and observed numeric arguments. Arbitrary inputs, environment variables and target dependency versions remain unverified. CI separately compares lock files. Unknowns can hide differences. Choose the same known-good test and configuration. The dashboard offers comparison links in the evidence panel.


## Runtime checks, memory and queries

```python
from pyforix import Recorder, invariant


@invariant(name="nonnegative")
def valid(balance):
    return balance >= 0


with Recorder(memory=True, sample_interval=50) as rec:
    rec.check(valid, -1)
```

Only register trusted Python predicates. Results are passed, violation or evaluation_error. Up to 1000 per session. A reference identifies the latest accepted event if any. Exceptions in predicates do not propagate. Use --memory for profiling. A sample includes Python current/peak and process RSS in bytes, including instrumentation. The process-wide peak can predate this session. The graph shows observed invocation relationships and durations. Snapshots at start and shutdown compare live Python allocations by file and line. Up to 25 positive net differences for traced project paths and GC counter deltas are saved. Snapshots are skipped if tracing is unavailable or its metadata exceeds 8 MiB. Other threads and intentional caches can contribute to growth. This does not verify a leak.

Run pyforix metrics UUID or pyforix query UUID 'FIND EVENTS WHERE variable = "balance" AND value < 0 LIMIT 50'. The subset supports EVENTS, CALLS, FUNCTIONS or FIRST CHANGE, AND, IS NULL and IS UNKNOWN plus indexed field comparisons on variable, function, value, type, event or line. Values refer to change projections. Numeric comparisons omit nonfinite and oversized values. Use short queries with at most 12 conditions and LIMIT 1–1000. The SQL execution deadline is 500 ms. No raw SQL, custom Python or filesystem access.



```text
FIND FIRST CHANGE WHERE variable = "user.email" AND value IS NULL
FIND CALLS WHERE function = "process_payment" AND argument.amount <= 0 LIMIT 50
FIND FUNCTIONS WHERE duration_ms > 500 ORDER BY duration_ms DESC LIMIT 25
```

Only captured dictionaries with string keys support dotted paths, up to eight components and 256 observed root changes. The query checks field snapshots at those changes. Missing fields are unknown. One argument name per CALLS query is supported. FUNCTIONS includes only observed completed intervals. A result page contains items, limit, next_cursor, warnings, rows_read and elapsed_ms. Pass --cursor N to the CLI. The dashboard submits the same expression and cursor in a JSON body to POST /api/v1/sessions/{id}/query. Cursors are bounded offsets and assume a stable recording.
