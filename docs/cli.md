# Local workflows

The development wheel includes server, profiling and pytest dependencies. The older extras remain valid for compatibility. The default dashboard opens a private launcher at startup. With `--no-browser`, open the printed launcher file once. The default port is 8000. If a requested port is busy the server selects another free loopback port and prints the address.

To reproduce a failed calculation, record `examples/exception/quantity.py`. The intentional division by zero exits with status 1. Select the exception inside calculate_total and inspect price 500, total 1500 and quantity 0. Follow the quantity binding back to its initial value of 3. Enable capture_source only for reviewed files before recording if you want to see the masked code.

Use `pyforix export SESSION --format json` to create SESSION.pyforix in the current directory. Sanitization is always on. Pass `--output` to choose a different unused path. Import with `pyforix import SESSION.pyforix`.

Use `flight_exceptions = ["ZeroDivisionError"]` under [recording] with flight capture to freeze history at the first matching observed exception, even if the application catches it. Names match exactly. The application continues normally. Other failures retain the current window at shutdown.

The flaky view displays saved attempt IDs, seeds, outcomes and grouped evidence from CLI experiments. Attempts that timed out have no recording. Deleting a session can leave its link unavailable in other attempts. The local browser cannot run tests. Invariants link to the latest accepted observation. Cross-lane evidence requires opt-in global capture and overlapping recorded calls. The first 10,000 known global updates are considered within the displayed frame limit, with up to 50 pairs shown. Equal names in one source do not establish object identity.

Comparison shows up to 50 matched call intervals ordered by candidate minus baseline wall time. Peak RSS means the largest recorded sample. Python peak comes from tracemalloc. Timings include recording overhead and need repeated measurements before concluding that a slowdown is reproducible. The possible duplicate deduction finding checks the most recent returned child at an assertion for two equal decreases on distinct lines within its last 128 changes. Intentional repeated debits can produce the same pattern.

Start with the [setup](../README.md). These commands refer to the installed pyforix executable. Replace SESSION, GOOD and BAD with UUIDs. Use a separate data home for test automation.

```text
pyforix record examples/banking/buggy.py
pyforix record --module package.main --root . -- --input "two words"
pyforix record app.py --mode lightweight
pyforix record app.py --memory --threads --tasks
pyforix record app.py --flight-recorder --max-events 10000
pyforix sessions list
pyforix sessions show SESSION
pyforix inspect SESSION --event 9
pyforix inspect SESSION --event 9 --step back
pyforix history SESSION f2 balance
pyforix analyze SESSION --format json
pyforix compare GOOD BAD --format json
pyforix query SESSION 'FIND EVENTS WHERE variable = "balance" AND value < 10000 LIMIT 20'
pyforix metrics SESSION
pyforix export SESSION --sanitize --format json --output run.json
pyforix import run.json
pyforix report BAD --baseline GOOD --output evidence
pyforix recover SESSION
pyforix dashboard --no-browser
```

For single-test recordings, --test NODE_ID verifies both recordings refer to the selected test. The dashboard accepts --host 127.0.0.1 only. Use --port or [server] port in pyforix.toml to choose a port from 1024 through 65535. Session commands emit JSON or confirmation prompts. Session deletion requires confirmation or --yes. The optional report flag --fail-on-difference returns 3 for a binding or structural difference, 4 for incompatible recordings. No comparison gate is enabled by default. A difference is not a test verdict. Keep original pytest exit status in CI. Reports contain event references and exclude captured values. Only use trusted compatible baselines, inspect checksums and review all artifacts. Never send raw recordings as public artifacts.

The flight flag turns --max-events into a retained observation window, default 10000. The independent TOML max_events still limits total observation count. With a positive flight_events window, flight_seconds bounds elapsed time between retained observations and flight_bytes limits the sum of encoded checkpoint and delta bytes. Zero disables each additional limit. max_session_bytes separately covers SQLite storage. A checkpoint too large for the window interrupts capture with flight_window_limit. Whole checkpoint segments are trimmed transactionally so fewer than the requested count can remain. The retained data is already on disk. A failure flushes the tail under normal shutdown. The SDK trigger() and false checks stop flight capture. Destroying files cannot guarantee physical erasure.

--threads affects threads started during tracing. Join workers before leaving the scope. --tasks identifies asyncio tasks at callbacks, recording suspension as unsupported segments. Lane order is observation order only. Existing threads, native frames and distributed processes are out of scope. Event timing includes recorder overhead.

Run `pyforix flaky tests/test_example.py::test_example --runs 10 --timeout 60` only for a trusted, isolated test node. Each attempt runs pytest in a subprocess with separate pytest temporary storage and a different PYTHONHASHSEED. It can still touch external resources, project files and shared services. Timeout terminates the direct process. No reliable race diagnosis or isolation of descendants is claimed.

[SDK, rule and plugin details](sdk.md) · [Benchmarks](benchmarks.md) · [Security](../SECURITY.md)
