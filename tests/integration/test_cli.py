from __future__ import annotations

import json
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

    version = pyproject["project"]["version"]
    assert piccolo_sql_guard.__version__ == version
    assert result.stdout.strip() == f"piccolo-sql-guard {version}"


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


def test_migration_checks_ddl_arguments_only(tmp_path: Path) -> None:
    path = tmp_path / "migration.py"
    path.write_text(
        """from piccolo.engine import engine_finder
from piccolo.apps.migrations.auto.migration_manager import MigrationManager

async def apply(name, other):
    engine = engine_finder()
    if engine is None:
        return
    ddl = "CREATE TABLE example (id int)"
    await engine.run_ddl(ddl, in_pool=False)
    await engine.run_ddl(ddl="DROP TABLE example" if enabled else ddl)
    await engine.run_ddl(f"CREATE TABLE {name} (id int)")
    await engine.run_ddl(in_pool=False, ddl=name)
    await other.run_ddl(name)

manager = MigrationManager()
manager.add_raw(apply)
manager.add_raw_backwards(apply)
"""
    )
    result = _run(["--format", "json", str(path)], cwd=tmp_path)
    assert result.returncode == 1
    diagnostics = json.loads(result.stdout)
    assert [item["line"] for item in diagnostics] == [11, 12]
    assert all("run_ddl" in item["message"] for item in diagnostics)
