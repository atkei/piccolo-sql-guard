from pathlib import Path

import pytest

from piccolo_sql_guard.config import Config
from piccolo_sql_guard.engine import run_engine

FIXTURES = Path(__file__).parent.parent / "fixtures"


@pytest.mark.parametrize(
    ("fixture", "minimum"),
    [
        ("fstring_raw", 2),
        ("imported_table_fstring_raw", 1),
        ("ilike_fstring_builder", 1),
        ("concat_raw", 1),
        ("percent_format_raw", 1),
        ("dot_format_raw", 1),
        ("querystring_fstring", 2),
        ("unsafe_builder_fn", 1),
        ("chained_unsafe_builder", 1),
        ("imported_table_builder", 1),
        ("mixed_params_builder", 1),
        ("token_builder", 1),
    ],
)
def test_detects_legacy_violations_at_sql_boundary(fixture: str, minimum: int) -> None:
    result = run_engine([FIXTURES / "unsafe" / f"{fixture}.py"], Config())
    assert not (result.internal_errors or result.parse_errors)
    assert len(result.diagnostics) >= minimum
    for diagnostic in result.diagnostics:
        assert diagnostic.path.endswith(f"{fixture}.py")
        assert diagnostic.line > 0
        assert "bind data separately" in diagnostic.message


@pytest.mark.parametrize(
    "fixture",
    [
        "safe/allowlisted_builder",
        "safe/safe_token_builder",
        "safe/bool_param_builder",
        "safe/chained_safe_builders",
        "safe/enum_param_builder",
        "safe/ilike_placeholder",
    ],
)
def test_no_exception_for_previously_permitted_builders(fixture: str) -> None:
    result = run_engine([FIXTURES / f"{fixture}.py"], Config())
    assert not (result.internal_errors or result.parse_errors)
    assert result.diagnostics


@pytest.mark.parametrize(
    "fixture",
    [
        "safe/literal_raw",
        "safe/placeholder_binding",
        "non_piccolo/django_like_raw",
        "non_piccolo/unrelated_querystring",
        "non_piccolo/type_checking_only_import",
    ],
)
def test_accepts_literal_sql_and_does_not_flag_unrelated_calls(fixture: str) -> None:
    result = run_engine([FIXTURES / f"{fixture}.py"], Config())
    assert not (result.internal_errors or result.parse_errors or result.diagnostics)
