from pathlib import Path

import pytest

from piccolo_sql_guard.config import Config
from piccolo_sql_guard.engine import run_engine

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
        ('Book.raw("SELECT id FROM book WHERE title = {}", f"%{term}%")', 0),
        ('def f():\n    stmt = "SELECT 1"\n    Book.raw(stmt)', 0),
        ('def f():\n    if enabled:\n        stmt = "SELECT 1"\n    Book.raw(stmt)', 1),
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
        ("connection.execute()", 1),
        ("connection.cursor()", 0),
        ("transaction.connection.cursor()", 0),
        ('connection.cursor("SELECT 1")', 0),
        ('connection.cursor(query="SELECT 1")', 0),
        ("connection.cursor(builder())", 1),
        ("connection.cursor(query=builder())", 1),
        ("connection.cursor(*args)", 1),
        ("connection.cursor(**kwargs)", 1),
        (
            'def f():\n    stmt = "SELECT 1"\n    Book.raw(stmt)\n'
            'async def g():\n    stmt = "SELECT 2"\n    Book.raw(stmt)',
            0,
        ),
        (
            'def f():\n    stmt = "SELECT 1"\n    Book.raw(stmt)\n'
            "def g(stmt):\n    Book.raw(stmt)",
            1,
        ),
        (
            'def f():\n    stmt = "SELECT 1"\n    stmt = builder()\n    Book.raw(stmt)',
            1,
        ),
        ('def f():\n    ALL = "SELECT 1"\n    Book.raw(ALL)', 1),
        ('def f():\n    global stmt\n    stmt = "SELECT 1"\n    Book.raw(stmt)', 1),
        (
            'def outer():\n    stmt = "SELECT 1"\n'
            "    def inner():\n        Book.raw(stmt)\n    inner()",
            1,
        ),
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
        Config(sql_driver_receivers=["connection", "transaction.connection"]),
    )
    assert not (result.internal_errors or result.parse_errors)
    assert len(result.diagnostics) == expected


def test_driver_check_works_without_piccolo_import(tmp_path: Path) -> None:
    path = tmp_path / "driver.py"
    path.write_text('await connection.fetch(f"SELECT {column}")', encoding="utf-8")
    result = run_engine([path], Config(sql_driver_receivers=["connection"]))
    assert len(result.diagnostics) == 1
