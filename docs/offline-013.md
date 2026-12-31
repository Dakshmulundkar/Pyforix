# PyForix 0.1.3 offline workflows

Local candidate. Install the web extra for the dashboard or all extras for the examples with memory and pytest. The Python recorder works independently. No account or remote collector is required.

## Compatibility

0.1.3 reads older version 1 recordings. New recordings use compact version 2 deltas with version 1 checkpoints. Use the updated viewer when opening them. Stop an older dashboard and start the viewer from the environment where the new package is installed. Check both environments using `pyforix doctor --sanitized`. Sharing a reviewed portable JSON case avoids sending a live SQLite database.

## First investigation

```sh
pyforix doctor --sanitized
pyforix demo
```

The demo runs the embedded banking examples in temporary storage. The assertion in buggy.py is deliberate. Inspect event 9 and expand balance. Choose fixed.py under Trusted baseline. Enter 8000 and select Check. Event 10 records 6000 after line 8. An observation describes the state when the interpreter reached that event. The preceding line is a lead, and the code and change history explain the duplicate withdrawal. Exit the demo to discard the temporary directory. An abrupt shutdown may leave temporary data.

For a successful process with a wrong result, save this as price.py.

```python
def charge(total, discount):
    total -= discount
    total -= discount
    return total

print(charge(100, 10))
```

Run `pyforix record --source price.py`, remove the second deduction and record again. Use `pyforix dashboard` to open the earlier run and expand total inside charge. Check 90, choosing the reviewed second run as baseline. The earlier result is 80. No exception is required.

## Configure a project

Run commands from the project directory. `pyforix init --profile standard` previews changes and prompts on a terminal. Add `--yes` for automation. Profiles are private (lightweight calls without source or locals), standard (masked variables) and source (masked variables and code). All three turn off global capture. Masking can miss secrets. The authenticated Settings view edits the same pyforix.toml, including event and byte limits. Settings apply to future runs. Review the project folder before saving. The editor rejects redirected files and unsupported layouts. After an interrupted save, check for a stale .pyforix.toml.lock before retrying. Keep that file private.

Explicit CLI options override environment settings, project configuration and defaults, in that order. Use `--source` or `--no-source` per run. Masked UTF-8 source is limited to 16 KiB before masking and half the configured event budget after escaping. Old omitted recordings have no digest of the original code. PyForix never substitutes the current checkout.

`pyforix record --open app.py` starts the viewer after recording. Close the server to return the target exit status. To reopen, use `pyforix dashboard --session UUID`. The default unhandled exception summary omits the message and source. `--verbose` prints the original traceback, which can expose secrets. Program output, explicit exit messages and third-party hooks remain under the program's control.

## Compare recorded executions or historical source

The recording selector works without Git. It groups earlier runs of the same recorded entry path and project label first and offers other completed and failed attempts, with timestamps and short IDs. Load additional pages for older runs. A failed reference retains a quality warning. A matching filename can refer to unrelated files, especially when both project labels are empty. Set PYFORIX_PROJECT to distinguish projects. Automatic comparison never promotes a run to a trusted value baseline.

In a trusted local repository, `pyforix record --source --git --open app.py` checks that the script matches HEAD, allowing CRLF normalization. It tags that run with the full commit ID. This check applies to that file only. Other files, dependencies, arguments and inputs can differ. To compare uncommitted changes, record using `--source` without `--git`, then use `pyforix dashboard --git-file app.py` from the project directory. The dashboard only has access to history for the CLI-selected file. The API accepts revision IDs from that launch's list. It accepts no client paths, branches or Git options.

The history picker shows HEAD and up to 30 recent commits affecting the selected path. Renamed paths, deleted files, omitted source, partial clones and shallow repositories can limit availability. Code must be regular UTF-8 Python source up to 16 KiB with a unique matching saved file and no more than 1,500 lines. Historical code is masked with the current project's policy. Source comparisons omit masked differences. The recording's original masked view stays unchanged. Completed runs labeled with that exact commit on loaded pages can be selected for execution comparison. Commit labels are hints, including labels supplied through PYFORIX_COMMIT. No remote fetch, checkout or execution of old code occurs.

## Review and share

Replace uppercase arguments with real IDs. Select a reviewed baseline yourself. Inspect the first 64 changes of a numeric, boolean or null binding within one invocation.

```sh
pyforix explain CANDIDATE f2 balance --expected 8000 --baseline BASELINE
pyforix sessions prune --keep 20
pyforix case CANDIDATE --start 6 --end 11
pyforix case CANDIDATE --start 6 --end 11 --output withdrawal.pyforix
pyforix case CANDIDATE --start 9 --end 10 --html --output findings.html
pyforix import withdrawal.pyforix
```

Prune previews until you explicitly add --apply. Check recording size, peak queue depth and waits in Overview. Restrict include_paths or functions in pyforix.toml when recording a busy project. The session limit is a cap, not a forecast of free disk space.

Value comparison aligns changes by occurrence. It abstains on repeated invocations, mismatched recorded inputs or scope, unavailable bindings and incomplete histories. It cannot infer unchanged writes, unobserved external inputs or general causality. Direct argument and return links require simple named expressions with adjacent recorded evidence. Alias and mutation tracking across frames is limited. Bookmarks (512), watches (24) and the selected baseline are local to one recording and are deleted with it.

Cases use the existing portable JSON validator and checksum. Eligible recordings are synchronous, complete, at most 10,000 observations and subject to the 8 MiB interchange budget. Portable ranges must contain complete invocations. Import starts a fresh event sequence at 1 and keeps the original run outcome. HTML accepts arbitrary contiguous ranges within those limits. Paths become file numbers. Code, annotations, preferences and free-text values are excluded. Review function names, exception types, variable names and numbers. A checksum detects changes and does not establish authorship. Import reconstructs observations without executing the program. Treat imported evidence as untrusted.

## Repeated failures

Set PYFORIX_PROJECT to a non-sensitive label such as books before capturing. Run `pyforix sessions search --project-label books --reviewed-pass UUID` to see which issue fingerprints occurred both before and after a reviewed pass. This timing is a recurrence signal. Confirm the same scenario ran on the pass. Old unlabeled recordings remain searchable.

```sh
python -m pytest -p pyforix.integrations.pytest_plugin --pyforix --pyforix-failures-only
pyforix compare BASELINE CANDIDATE
```

Keep a trusted pass by running once without --pyforix-failures-only. Review a case before writing an HTML report. To opt into local Git checks, copy scripts/hooks/pre-commit to .git/hooks/pre-commit only if no hook is already installed and mark it executable on Unix. It runs the working tree's tests with the active Python. No hook is installed automatically.

## Disconnected installation

On a connected machine matching the target OS, architecture and Python, prepare a reviewed requirements lock with hashes for the local wheel and each dependency. Use `python -m pip download --require-hashes --only-binary=:all: -r requirements.lock -d wheels`. Transfer the wheelhouse and trusted lock separately. On the offline machine run `python -m pip install --no-index --find-links wheels --require-hashes -r requirements.lock` and `python -m pip check`. Use pinned package names rather than remote URL requirements. Never copy a developer environment or recordings into the wheelhouse.

The built-in HTTPS sender is removed. Migrate old webhook calls to a local callback. A recorded program, user callback, browser extension or independent exporter can still access the network. Use OS network restrictions for isolation.
