from importlib.metadata import version

from typer.testing import CliRunner

from pyforix import __version__
from pyforix.cli.main import app


def test_version() -> None:
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == version("pyforix") == __version__
