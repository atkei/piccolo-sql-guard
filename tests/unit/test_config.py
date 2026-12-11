from pathlib import Path

import pytest

from piccolo_sql_guard.config import load_config


def test_default_config() -> None:
    config = load_config(None)
    assert config.piccolo_modules == ["piccolo"]
    assert config.output_format == "text"


def test_load_pyproject_toml(tmp_path: Path) -> None:
    config_file = tmp_path / "pyproject.toml"
    config_file.write_text(
        "[tool.piccolo-sql-guard]\n"
        'exclude = [".venv"]\n'
        'piccolo_modules = ["piccolo", "mypkg.piccolo"]\n'
    )
    config = load_config(config_file)
    assert ".venv" in config.exclude
    assert "mypkg.piccolo" in config.piccolo_modules


def test_load_standalone_toml(tmp_path: Path) -> None:
    config_file = tmp_path / "piccolo-sql-guard.toml"
    config_file.write_text('sql_driver_receivers = ["connection"]\n')
    assert load_config(config_file).sql_driver_receivers == ["connection"]


def test_invalid_toml_raises(tmp_path: Path) -> None:
    config_file = tmp_path / "piccolo-sql-guard.toml"
    config_file.write_text("this is not toml ][[\n")
    with pytest.raises(ValueError, match="invalid TOML"):
        load_config(config_file)


def test_missing_explicit_file_raises(tmp_path: Path) -> None:
    # Explicitly pointing --config at a missing file must not silently fall
    # back to defaults — the user expected that file to be loaded.
    with pytest.raises(ValueError, match="cannot read config"):
        load_config(tmp_path / "nonexistent.toml")


@pytest.mark.parametrize(
    "setting",
    [
        "select = []",
        "ignore = []",
        "builder_allowlist = []",
        "pqs004_max_iterations = 5",
    ],
)
@pytest.mark.parametrize("filename", ["pyproject.toml", "piccolo-sql-guard.toml"])
def test_removed_setting_is_config_error(
    tmp_path: Path, filename: str, setting: str
) -> None:
    config_file = tmp_path / filename
    header = "[tool.piccolo-sql-guard]\n" if filename == "pyproject.toml" else ""
    config_file.write_text(header + setting + "\n")
    with pytest.raises(ValueError, match="unsupported setting"):
        load_config(config_file)
