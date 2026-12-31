"""Check local distributions and curated demo assets. Never upload anything."""

import argparse
import hashlib
import json
import lzma
import re
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(dist: Path = ROOT / "dist") -> list[Path]:
    wheels = list(dist.glob("pyforix-*.whl"))
    archives = list(dist.glob("pyforix-*.tar.gz"))
    if len(wheels) != 1 or len(archives) != 1:
        raise ValueError("Expected one wheel and one source distribution")
    with zipfile.ZipFile(wheels[0]) as wheel, tarfile.open(archives[0]) as source:
        names = set(wheel.namelist())
        if wheel.testzip() is not None:
            raise ValueError("Wheel integrity failure")
        packaged = {name.split("/src/", 1)[-1] for name in source.getnames() if "/src/" in name}
        expected = {
            "pyforix/py.typed",
            "pyforix/api/static/index.html",
            "pyforix/api/static/THIRD_PARTY_LICENSES.md",
            "pyforix/query/grammar.lark",
            "pyforix/integrations/pytest_plugin.py",
        }
        expected.update(
            p.relative_to(ROOT / "src").as_posix() for p in (ROOT / "src/pyforix").rglob("*.py")
        )
        expected.update(
            "pyforix/storage/migrations/" + p.name
            for p in (ROOT / "src/pyforix/storage/migrations").glob("*.sql")
        )
        expected.update(
            p.relative_to(ROOT / "src").as_posix()
            for p in (ROOT / "src/pyforix/api/static").rglob("*")
            if p.is_file()
        )
        if expected - (names & packaged):
            raise ValueError("Missing packed application resources")
        extra = {n for n in names if ".dist-info/" not in n} - expected
        if extra or packaged != expected:
            raise ValueError("Unexpected files in the Python package")
        metadata = BytesParser().parsebytes(
            wheel.read(next(n for n in names if n.endswith(".dist-info/METADATA")))
        )
        version = metadata["Version"]
        if metadata["Name"] != "pyforix" or not re.fullmatch(r"\d+\.\d+\.\d+", version or ""):
            raise ValueError("Expected a final PyForix release version")
        if (
            wheels[0].name != f"pyforix-{version}-py3-none-any.whl"
            or archives[0].name != f"pyforix-{version}.tar.gz"
        ):
            raise ValueError("Distribution versions disagree")
        if metadata["License-Expression"] != "Apache-2.0" or not any(
            n.endswith(".dist-info/licenses/LICENSE") for n in names
        ):
            raise ValueError("Missing Apache license")
        if "Repository, https://github.com/Dakshmulundkar/Pyforix" not in metadata.get_all(
            "Project-URL", []
        ):
            raise ValueError("Missing repository metadata")
        for name in names | set(source.getnames()):
            if any(
                term in name.lower()
                for term in (
                    "__pycache__",
                    ".pyc",
                    ".sqlite",
                    ".env",
                    "/sessions/",
                    "manifest.json",
                    "node_modules",
                )
            ):
                raise ValueError("Unexpected private or build artifact")
        prefix = archives[0].name.removesuffix(".tar.gz")
        root_files = {
            "README.md",
            "SECURITY.md",
            "pyproject.toml",
            "pyforix.example.toml",
            "LICENSE",
            "PKG-INFO",
            ".gitignore",
        }
        allowed = {f"{prefix}/{name}" for name in root_files}
        allowed.update(f"{prefix}/src/{name}" for name in expected)
        if set(source.getnames()) - allowed:
            raise ValueError("Unexpected file outside the source package")
        for name in expected:
            current = (ROOT / "src" / name).read_bytes()
            if "/static/assets/" in name and (
                not name.endswith((".js.xz", ".css.xz"))
                or not lzma.decompress(current, memlimit=32 << 20)
            ):
                raise ValueError("Invalid compressed viewer asset")
            member = source.extractfile(f"{prefix}/src/{name}")
            if member is None or member.read() != current or wheel.read(name) != current:
                raise ValueError(f"Stale application resource {name}")
    demo = ROOT / "demo"
    data = json.loads((demo / "manifest.json").read_bytes())
    assert data["schema"] == 1 and len(data["sessions"]) == 5
    for session in data["sessions"]:
        assert session["samples"]
        for sample in session["samples"]:
            assert set(sample) == {"seq", "rss_bytes", "python_current_bytes", "python_peak_bytes"}
            assert all(type(value) is int and value >= 0 for value in sample.values())
    assert data["tax"]["baseline"]["scalar_number"] == 0.18
    assert data["tax"]["candidate"]["scalar_number"] == 0.28
    assert all(
        set(event["values"]) <= {"amount", "balance", "rate", "denominator", "numerator"}
        for session in data["sessions"]
        for event in session["events"]
    )
    assets = [p for p in (demo / "dist").rglob("*") if p.is_file()]
    assert demo / "dist/index.html" in assets
    for path in assets:
        if path.suffix not in (".js", ".html", ".css") or path.is_symlink():
            raise ValueError("Unexpected demo resource")
        if any(
            pattern in path.read_bytes()
            for pattern in (b"/api/v1", b"PYFORIX_HOME", b"CANARY", b"recording.sqlite3")
        ):
            raise ValueError("Local-only content in demo")
    return [*wheels, *archives, demo / "manifest.json", *sorted(assets)]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Release verification requires Python assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    dist = parser.parse_args().dist.resolve()
    files = verify(dist)
    lines = [
        hashlib.sha256(p.read_bytes()).hexdigest() + "  " + p.relative_to(ROOT).as_posix()
        for p in files
    ]
    (dist / "SHA256SUMS").write_bytes(("\n".join(lines) + "\n").encode("ascii"))
    print(f"Verified {len(files)} local files. Checksums saved in {dist / 'SHA256SUMS'}.")
