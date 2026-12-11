from pathlib import Path

import pytest

from piccolo_sql_guard.config import Config
from piccolo_sql_guard.engine import run_engine
from piccolo_sql_guard.rules.registry import get_rules

PREFIX = """
from piccolo.table import Table
from piccolo.querystring import QueryString

class Book(Table):
    pass

ALL = "SELECT id FROM book"
RECENT = "SELECT id FROM book ORDER BY id DESC"
"""


@pytest.mark.parametrize(
    ("snippet", "expected"),
    [
        ('Book.raw("SELECT id FROM book WHERE id = {}", 7)', 0),
        ('Book.raw(sql="SELECT id FROM book")', 0),
        ("Book.raw(ALL)", 0),
        ("Book.raw(RECENT if enabled else ALL)", 0),
        ("QueryString(ALL)", 0),
        ('Book.raw("SELECT id " "FROM book")', 0),
        ('Book.raw("SELECT id " + "FROM book")', 1),
        ('Book.raw(f"SELECT {column} FROM book")', 1),
        ('Book.raw(" ".join(["SELECT id", "FROM book"]))', 1),
        ("Book.raw(builder())", 1),
        ("Book.raw(ALL if enabled else builder())", 1),
        ("Book.raw(**options)", 1),
        ("Book.raw(sql=builder())", 1),
        ("ALL = builder()\nBook.raw(ALL)", 1),
        ("def f(ALL):\n    Book.raw(ALL)", 1),
        ("def f():\n    Book.raw(ALL)\n    ALL = builder()", 1),
        ('COMBINED = "SELECT id " + "FROM book"\nBook.raw(COMBINED)', 1),
        ('connection.execute("SELECT 1")', 0),
        ("transaction.connection.execute(builder())", 1),
        ("connection.fetch(query=builder())", 1),
        ("unrelated.execute(builder())", 0),
    ],
)
def test_strict_templates_and_driver_receivers(
    tmp_path: Path, snippet: str, expected: int
) -> None:
    path = tmp_path / "example.py"
    path.write_text(PREFIX + snippet + "\n", encoding="utf-8")
    result = run_engine(
        [path],
        get_rules(),
        Config(sql_driver_receivers=["connection", "transaction.connection"]),
    )
    assert not (result.internal_errors or result.parse_errors)
    assert [d.rule_code for d in result.diagnostics] == ["PQS005"] * expected


def test_driver_check_works_without_piccolo_import(tmp_path: Path) -> None:
    path = tmp_path / "driver.py"
    path.write_text('await connection.fetch(f"SELECT {column}")', encoding="utf-8")
    result = run_engine(
        [path], get_rules(), Config(sql_driver_receivers=["connection"])
    )
    assert [d.rule_code for d in result.diagnostics] == ["PQS005"]
