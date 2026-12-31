<h1 align="center">PyForix</h1>

<p align="center"><strong>Time-travel debugging and execution comparison for Python</strong></p>

<p align="center">
  <a href="https://github.com/Dakshmulundkar/Pyforix/actions/workflows/checks.yml"><img src="https://github.com/Dakshmulundkar/Pyforix/actions/workflows/checks.yml/badge.svg?branch=main" alt="CI checks on main"></a>
  <a href="https://pypi.org/project/pyforix/"><img src="https://img.shields.io/pypi/v/pyforix" alt="Latest PyPI release"></a>
  <a href="https://pypi.org/project/pyforix/"><img src="https://img.shields.io/pypi/pyversions/pyforix" alt="Python versions supported by the latest PyPI release"></a>
  <a href="https://github.com/Dakshmulundkar/Pyforix/blob/main/pyproject.toml"><img src="https://img.shields.io/badge/status-alpha-D97706" alt="Development status: alpha"></a>
  <a href="https://github.com/Dakshmulundkar/Pyforix/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-087F73" alt="Apache License 2.0"></a>
</p>

<p align="center">
  <a href="https://github.com/Dakshmulundkar/Pyforix#installation">Installation</a> ·
  <a href="https://github.com/Dakshmulundkar/Pyforix#quickstart">Quickstart</a> ·
  <a href="https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/cli.md">CLI</a> ·
  <a href="https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/sdk.md">Python SDK</a> ·
  <a href="https://github.com/Dakshmulundkar/Pyforix/blob/main/CONTRIBUTING.md">Contributing</a>
</p>

PyForix records a Python program so you can step backward from a failure, follow a variable through earlier calls, and compare two runs side by side. Recordings stay in local SQLite databases. The dashboard works offline.

**Why did a withdrawal of 2,000 leave only 6,000 in a 10,000 account?** At event 9, the balance is already 8,000. The highlighted line is about to subtract the same amount again.

![PyForix Explorer showing the second deduction in buggy.py, the call stack, and the history of balance at event 9](https://raw.githubusercontent.com/Dakshmulundkar/Pyforix/main/docs/images/explorer.png)

## Features

| Workflow | What you can do |
| --- | --- |
| Replay a failure | Jump to an exception and step through recorded lines, stack frames, and local values. |
| Trace a variable | Follow its updates within a frame or query events by name and value. |
| Compare executions | Inspect a possible divergence between a baseline and a failing run, then open the corresponding events. |
| Investigate flaky tests | Keep failed pytest recordings or repeat a test with different hash seeds. |
| Profile a run | Explore call durations, process memory samples, and Python allocation peaks. |
| Limit recording size | Use flight recorder mode to retain a rolling window of recent events. |
| Investigate a cause | Follow possible inputs to an assignment or play to a historical breakpoint such as `variable = "balance" AND value < 8000`. |
| Triage across runs | Group exceptions and search by function, release, Git revision or OpenTelemetry trace ID. |
| Detect slowdowns | Check matched calls for increases of at least 20% and 1 ms, then repeat the measurement. |
| Sample web requests | Use the [experimental request adapters](https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/sdk.md#request-recording) for FastAPI, Flask and Django. |

## Installation

PyForix is **alpha** software for **CPython 3.12, 3.13 and 3.14**. Python 3.14 requires PyForix 0.1.1 or later. In an activated virtual environment, install the published package with the following commands.

```sh
python -m pip install --upgrade "pyforix[all]"
pyforix --version
```

Starting with 0.1.2, `python -m pip install pyforix` installs the recorder, SDK, replay, comparison and query tools. Choose `pyforix[web]` for the offline dashboard, `pyforix[profiling]` for memory samples, or `pyforix[pytest]` for pytest and flaky runs. The walkthrough uses `pyforix[all]`. No separate database server or Node.js installation is needed to run it.

For isolated CLI use, run `pipx install "pyforix[all]"`. The recorder runs scripts in its own environment. Install PyForix alongside your project dependencies for application debugging and pytest.

The dashboard uses FastAPI below 0.142 to preserve older OpenTelemetry SDK pins. If your project needs newer FastAPI, record with core PyForix and open the same recordings with a separate dashboard environment. Check existing dependency conflicts with `python -m pip check`.

To follow the banking walkthrough, clone the repository and enter its root directory.

```sh
git clone https://github.com/Dakshmulundkar/Pyforix.git
cd Pyforix
```

For a source installation, build the dashboard with Node.js 24 and npm before installing from the checkout.

```sh
npm --prefix dashboard ci
npm --prefix dashboard run build
python -m pip install ".[all]"
```

> **Privacy** — Record only trusted programs. Local variables can contain credentials and personal data. Keep recordings private and review [the security guidance](https://github.com/Dakshmulundkar/Pyforix/blob/main/SECURITY.md) before sharing any output.

## Quickstart

With 0.1.3 and the web extra, try `pyforix demo` to investigate two local banking runs without a checkout. Close the server to discard this temporary example. For your own project, start with `pyforix doctor`. Use `pyforix record --source --open app.py` after reviewing the file. Omit `--source` to use the project setting. Source capture defaults to off.

**Why did the balance drop twice?** Open the failed run at event 9, expand **balance**, choose **fixed.py** as the trusted baseline, and check an expected final value of `8000`. The next observation is `6000`. Jump to the first difference to see the preceding deduction. The same workflow works for a wrong answer without an exception. See [offline workflows and limits](https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/offline-013.md).

### Compare earlier runs and local Git history

Open **Compare** to see earlier recordings, including failed attempts. PyForix selects the most recent earlier recording with the same recorded filename and project label. You can pick another run from the list. An automatic match is a suggestion. Check inputs before relying on it.

For a tracked, unchanged Python script in a trusted local repository, run the following after reviewing the source.

```sh
pyforix record --source --git --open app.py
```

Expand **Local Git history** to compare masked code from a local commit with the saved code. To use an existing recording, start `pyforix dashboard --git-file app.py`. Only an actual recording can show past variable values. PyForix does not fetch from a remote, switch branches or run historical code.

### Record the examples manually

From the repository root, record the [fixed withdrawal](https://github.com/Dakshmulundkar/Pyforix/blob/main/examples/banking/fixed.py) as your baseline and then the [buggy version](https://github.com/Dakshmulundkar/Pyforix/blob/main/examples/banking/buggy.py).

To see the source panel shown above, first review the example files and enable masked source capture in `pyforix.toml` at the repository root. This is optional and applies to new recordings.

```toml
[recording]
capture_source = true
```

```sh
pyforix record examples/banking/fixed.py --memory
pyforix record examples/banking/buggy.py --memory
```

The second command intentionally raises `AssertionError` and exits with status 1. Both recordings are saved. Start the dashboard in the same terminal.

```sh
pyforix dashboard
```

The browser opens through a one-time launcher. The server listens on loopback and defaults to `127.0.0.1:8000`.

1. Open the failed recording in **Explorer** and select **AssertionError**.
2. Step back into `withdraw` and select `balance`. Under **Binding history**, move between events 9 and 10 to see the change from 8,000 to 6,000.
3. Open **Compare** and choose the successful recording under **Compare with**. Follow the event links to inspect each run.

![Side-by-side comparison of the balance in the fixed and buggy withdrawal recordings](https://raw.githubusercontent.com/Dakshmulundkar/Pyforix/main/docs/images/comparison.png)

A line event shows values **before** that line executes. Replay reads recorded observations and cannot undo external side effects. A comparison points to a difference worth investigating, and the source shows why it happened.

## More ways to use PyForix

### Inspect recordings in the terminal

Run `pyforix sessions list` to find the session IDs. Replace `GOOD` with the baseline ID and `BAD` with the failed session ID.

```sh
pyforix inspect BAD --event 9
pyforix history BAD f2 balance
pyforix analyze BAD --format json
pyforix compare GOOD BAD --format json
```

### Keep failed pytest runs

Run this in a project with PyForix installed. Recording is opt-in for each pytest invocation.

```sh
pytest --pyforix --pyforix-failures-only
```

### Trace a single function

Save this example in a Python file in your project and run it normally. Open the resulting recording with `pyforix dashboard`.

```python
from pyforix import trace


@trace
def withdraw(balance: int, amount: int) -> int:
    balance -= amount
    return balance


print(withdraw(10_000, 2_000))
```

## Documentation

- [CLI reference](https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/cli.md) · [Python SDK](https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/sdk.md) · [Configuration example](https://github.com/Dakshmulundkar/Pyforix/blob/main/pyforix.example.toml)
- [Architecture](https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/architecture.md) · [Recording format](https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/trace-format.md) · [Local API](https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/api.md)
- [Benchmarks and overhead](https://github.com/Dakshmulundkar/Pyforix/blob/main/docs/benchmarks.md) · [Security](https://github.com/Dakshmulundkar/Pyforix/blob/main/SECURITY.md) · [Contributing](https://github.com/Dakshmulundkar/Pyforix/blob/main/CONTRIBUTING.md)

## License

PyForix is licensed under the [Apache License 2.0](https://github.com/Dakshmulundkar/Pyforix/blob/main/LICENSE).
