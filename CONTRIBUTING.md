# Contributing

Building the local viewer requires Node, npm and a Python interpreter with the standard lzma module on PATH. Run `npm ci` and `npm run build` in dashboard before building distributions. The build compresses generated JS and CSS. FastAPI expands only requested assets and caches them in memory. The separate static demo build produces ordinary JS and CSS.

Run `python scripts/browser_check.py --history` in a trusted checkout to exercise Git and previous-run comparisons. Use `python benchmarks/storage.py --million` for the extended storage check. Allow at least 1 GiB of temporary storage.

The [release checklist](docs/releasing.md) covers build verification, optional dependencies, TestPyPI and production approval.

Read the [architecture](docs/architecture.md) and [security guidance](SECURITY.md). Run the CI checks before submitting. Add a regression test for each change. Keep fixtures synthetic and record them with the actual engine. Never commit recordings, generated demo data or private configuration.

## Windows contributor setup

Use PowerShell with uv 0.14.0 on PATH in the project folder. These optional settings keep Python, dependencies and recordings in the checkout.

```powershell
$env:UV_CACHE_DIR="$PWD\.uv-cache"
$env:UV_PYTHON_INSTALL_DIR="$PWD\.uv-python"
$env:PYFORIX_HOME="$PWD\.pyforix"
uv python install 3.12
uv sync --locked --group dev
.venv\Scripts\pyforix --version
.venv\Scripts\pyforix record examples/banking/buggy.py
$LASTEXITCODE
```

The buggy example intentionally raises AssertionError and exits with status 1. Run the fixed example with the same settings to create a comparison baseline.

## Local verification

From the repository root in PowerShell, run the following with Python 3.12 and repeat with 3.13 and 3.14. Check each exit code before continuing. Build the dashboard before packaging so the wheel includes current offline assets.

```powershell
uv sync --locked --python 3.12 --group dev
.venv\Scripts\python -m coverage run --source pyforix -m pytest -q
.venv\Scripts\python -m coverage report
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check src tests scripts benchmarks
.venv\Scripts\mypy --strict src/pyforix
npm --prefix dashboard ci
npm --prefix dashboard test
npm --prefix dashboard run build
.venv\Scripts\python scripts/build_demo.py
npm --prefix dashboard run demo
uv build
.venv\Scripts\python scripts/verify_release.py
.venv\Scripts\python scripts/concurrency_check.py
```

Review the generated checksums against the files you intend to use. The verifier writes a new manifest, so retain earlier checksums separately when comparing builds.

For the plain installation check, use a fresh virtual environment with pip and install the local wheel without extras. Run `python scripts/check_core.py` with that interpreter. In a second environment install the wheel with `[all]` and run `python scripts/installed_workflow.py`. The script exercises real targets from a temporary directory, restricts the child PATH and forces a port conflict on loopback. Run `python scripts/browser_check.py --large` for long timeline seeks and `python scripts/browser_check.py --trials` for recorded experiment and invariant navigation. The browser checks themselves require the development Node and Chromium tools. The installed application does not.

The concurrency check uses four worker threads, a queue of 16 and temporary recording storage. It compares every balance change with an independent sequence, checks the final state in each lane and scans the stored files for a synthetic credential. Run it again with the interpreter from the isolated wheel installation. Use normal Python mode so assertions run.

## Read-only demo smoke test

Run `python scripts/build_demo.py` with the installed package first. It generates the ignored demo manifest from the example programs. Use a local Docker engine and the locked dashboard dependencies. This test binds only to loopback. The image contains the curated static demo. Keep the editable dashboard and private recordings out of any public server.

```powershell
Push-Location dashboard
try { node node_modules/@playwright/test/cli.js install chromium } finally { Pop-Location }
$image = "pyforix-local-test:$([guid]::NewGuid())"
docker build --tag $image .
if ($LASTEXITCODE) { throw "Build failed" }
$container = docker run -d --rm -p 127.0.0.1::8080 --cap-drop ALL --security-opt no-new-privileges $image
if ($LASTEXITCODE) { throw "Container failed" }
try {
    if ((docker exec $container id -u) -ne '101') { throw "Unexpected user" }
    $env:PYFORIX_DEMO_URL = "http://$(docker port $container 8080/tcp)"
    Invoke-WebRequest $env:PYFORIX_DEMO_URL -MaximumRetryCount 4 -RetryIntervalSec 1
    foreach ($method in 'POST','DELETE','PUT') {
        $result = Invoke-WebRequest "$env:PYFORIX_DEMO_URL/api/v1/imports" -Method $method -SkipHttpErrorCheck
        if ($result.StatusCode -notin 403,404,405) { throw "Unexpected $method response" }
    }
    npm --prefix dashboard run e2e -- demo.spec.ts
    if ($LASTEXITCODE) { throw "Playback failed" }
} finally {
    docker stop $container
}
```
