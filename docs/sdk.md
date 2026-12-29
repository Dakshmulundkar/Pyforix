# Synchronous SDK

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
