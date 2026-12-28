# PyForix

Record a Python program, step through its history, and compare a failing run with a known-good one. PyForix stores observations in local SQLite databases and serves an offline dashboard.

[Repository](https://github.com/Dakshmulundkar/Pyforix) · [CLI](docs/cli.md) · [Python SDK](docs/sdk.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Installation

Use CPython 3.12 or 3.13 in a virtual environment. Install the local development wheel from the directory containing it.

```sh
python -m pip install ./pyforix-0.1.0.dev0-py3-none-any.whl
pyforix record app.py
pyforix dashboard
```

The wheel includes the web server, dashboard, profiler and pytest integration. No separate database or Node.js installation is required. The browser opens through a one-time launcher. The default address is http://127.0.0.1:8000. If that port is busy, PyForix prints the selected address.

**Record only trusted programs.** Local variables can contain credentials and personal data. Keep recordings private. To display masked source, review the target files first and enable `capture_source = true` under `[recording]` in [pyforix.toml](pyforix.example.toml).

## Investigate a failure

From a source checkout with PyForix installed, record both versions of the banking example.

```sh
pyforix record examples/banking/fixed.py
pyforix record examples/banking/buggy.py
pyforix dashboard
```

The second run intentionally fails. Open the failed session, select the assertion and step back to inspect the balance. The first deduction leaves 8,000. The second leaves 6,000. In **Compare**, select the successful run as the baseline.

A line observation shows values before that line runs. Navigating recorded history cannot undo external side effects. Comparison findings are leads to investigate.

## Capture tests and resource use

```sh
pytest --pyforix --pyforix-failures-only
pyforix record app.py --memory
pyforix sessions list
```

Ordinary pytest runs leave recording disabled. For a specific Python function, use the decorator inside your project.

```python
from pyforix import trace

@trace
def total(price, quantity):
    return price * quantity
```

## Development

See the [architecture](docs/architecture.md), [recording format](docs/trace-format.md), [benchmarks](docs/benchmarks.md) and [build instructions](CONTRIBUTING.md). This development version has no public release.

## License

[Apache License 2.0](LICENSE)
