# Releasing PyForix

The owner initiates each release from a reviewed commit on main. A push, pull request or tag cannot start the release workflow. Local validation does not upload anything.

## Prepare the accounts once

1. Require two-factor authentication for maintainers and protect main, especially workflow and dependency changes. Review the project name, owner and collaborator roles separately on each index.
2. In GitHub create environments named `testpypi` and `pypi`. Restrict both to main and configure required reviewers before registering a publisher. Use independent review and disallow bypass where available. GitHub can create an unprotected environment implicitly, so verify these settings explicitly.
3. Use the [Trusted Publisher setup](https://docs.pypi.org/trusted-publishers/adding-a-publisher/) on each index. Configure owner `Dakshmulundkar`, repository `Pyforix`, workflow `release.yml` and the matching environment name. Use a pending publisher on TestPyPI if needed. Keep tokens out of GitHub and remove obsolete upload credentials after the transition.

## Check the build

Use a clean checkout with uv 0.14.0 and Node 24. Run the checks in CONTRIBUTING.md. After the dashboard and demo builds, use an empty version-specific output folder. Do not reuse an old wheel when source or bundled assets change.

```powershell
uv build --out-dir dist/0.1.2
uv run --locked python scripts/verify_release.py --dist dist/0.1.2
uvx --from twine==7.0.0 twine check --strict dist/0.1.2/*.whl dist/0.1.2/*.tar.gz
```

Check Python bounds, classifiers, entry points, README image URLs and the SPDX license. Review LICENSE and the generated THIRD_PARTY_LICENSES.md for any new obligations. Inspect the archive allowlist, dependency audit and clean core and full installations. Confirm that no local traces, credentials or private paths are present. Keep the CLI entry point and pytest11 registration in pyproject.toml. Do not load arbitrary plugins during replay.

## Rehearse and release

1. Only when authorized, manually dispatch **Approved package release** from main with the exact version and destination `testpypi`. Review the run SHA, checks and distribution hashes before approving the environment. Only the publishing job receives OIDC access. It verifies the version and SHA-256 of both files before uploading them with attestations.
2. Test in an empty environment. Install reviewed dependencies from the normal index using the lock. Fetch only PyForix from TestPyPI. Do not combine indexes.

```powershell
uv venv --seed .venv-rehearsal
uv export --locked --all-extras --no-dev --no-emit-project -o .venv-rehearsal/deps.txt
.venv-rehearsal/Scripts/python.exe -m pip install --require-hashes -r .venv-rehearsal/deps.txt
.venv-rehearsal/Scripts/python.exe -m pip install --index-url https://test.pypi.org/simple/ --no-deps pyforix==0.1.2
.venv-rehearsal/Scripts/python.exe -m pip check
.venv-rehearsal/Scripts/python.exe scripts/installed_workflow.py
```

3. For production, independently authorize a `pypi` dispatch from the same commit. This is a fresh build. Compare both package hashes to the rehearsal before approval and investigate any mismatch. Never reuse a published filename.
4. Verify the project description, SHA-256 values and [provenance](https://docs.pypi.org/using-pypi/package-security/provenance/) for both files against the approved run. Repeat clean installation from PyPI. Attestations identify the publisher and hashes identify the files. Review source and dependencies separately.

If anything looks wrong, stop releases, preserve sanitized evidence and follow [SECURITY.md](../SECURITY.md). Coordinate yanking a bad release with the owner. Report suspected malware via PyPI's project security tab.
