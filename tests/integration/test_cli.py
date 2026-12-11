from __future__ import annotations

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import piccolo_sql_guard

FIXTURES = Path(__file__).parent.parent / "fixtures"
REPO_ROOT = Path(__file__).parent.parent.parent
SRC_ROOT = REPO_ROOT / "src"


def _run(args: list[str], *, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        f"{SRC_ROOT}{os.pathsep}{existing}" if existing else str(SRC_ROOT)
    )
    return subprocess.run(
        [sys.executable, "-m", "piccolo_sql_guard", *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
    )


def test_package_version_matches_cli_and_pyproject() -> None:
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())
    result = _run(["--version"])

    assert pyproject["project"]["version"] == "0.1.0"
    assert piccolo_sql_guard.__version__ == "0.1.0"
    assert result.stdout.strip() == "piccolo-sql-guard 0.1.0"


@pytest.mark.parametrize("option", ["--select", "--ignore"])
def test_removed_option_is_config_error(option: str) -> None:
    result = _run([option, "PQS005", str(FIXTURES / "safe" / "literal_raw.py")])
    assert result.returncode == 2
    assert option in result.stderr


def test_legacy_config_fails_through_cli(tmp_path: Path) -> None:
    config = tmp_path / "pyproject.toml"
    config.write_text('[tool.piccolo-sql-guard]\nselect = ["PQS001"]\n')
    result = _run([str(FIXTURES / "safe" / "literal_raw.py")], cwd=tmp_path)
    assert result.returncode == 2
    assert "unsupported setting(s): select" in result.stderr
