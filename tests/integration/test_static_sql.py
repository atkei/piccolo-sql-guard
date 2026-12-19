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


def test_sibling_methods_check_local_sql_independently(tmp_path: Path) -> None:
    path = tmp_path / "methods.py"
    path.write_text(
        PREFIX
        + """
class Repository:
    def one(self):
        sql = "SELECT 1"
        Book.raw(sql)

    async def two(self):
        sql = "SELECT 2"
        await connection.execute(sql)

class OtherRepository:
    def three(self):
        sql = "SELECT 3"
        return connection.execute(sql)
""",
        encoding="utf-8",
    )
    result = run_engine([path], Config(sql_driver_receivers=["connection"]))
    assert not (result.parse_errors or result.internal_errors or result.diagnostics)


def test_method_scope_keeps_conservative_binding_checks(tmp_path: Path) -> None:
    path = tmp_path / "method_scope.py"
    snippet = """
class Repository:
    def from_argument(self, sql):
        connection.execute(sql)

    def reassigned(self):
        sql = "SELECT 1"
        sql = choose_statement()
        connection.execute(sql)

    def nested(self):
        statement = "SELECT 1"
        def run():
            connection.execute(statement)
        return run()

    def shadows_module(self):
        ALL = choose_statement()
        Book.raw(ALL)
"""
    path.write_text(PREFIX + snippet, encoding="utf-8")
    result = run_engine([path], Config(sql_driver_receivers=["connection"]))
    assert not (result.parse_errors or result.internal_errors)
    assert len(result.diagnostics) == 4


@pytest.mark.parametrize(
    ("snippet", "expected"),
    [
        ("connection.cursor()", 0),
        ("connection.cursor(factory=sqlite3.Cursor)", 0),
        ('connection.cursor("SELECT 1")', 0),
        ('connection.cursor(query="SELECT 1")', 0),
        ("connection.cursor(statement)", 1),
        ("connection.cursor(factory=sqlite3.Cursor, query=statement)", 1),
        ("connection.cursor(factory=sqlite3.Cursor, **options)", 1),
        ("connection.cursor(*args)", 1),
    ],
)
def test_cursor_construction_is_distinct_from_sql_calls(
    tmp_path: Path, snippet: str, expected: int
) -> None:
    path = tmp_path / "cursor.py"
    path.write_text(snippet + "\n", encoding="utf-8")
    result = run_engine([path], Config(sql_driver_receivers=["connection"]))
    assert not (result.parse_errors or result.internal_errors)
    assert len(result.diagnostics) == expected


def test_configured_ddl_receiver_without_piccolo_import(tmp_path: Path) -> None:
    path = tmp_path / "driver.py"
    path.write_text(
        """async def migrate(ctx, ddl):
    await ctx.db.run_ddl(ddl="DROP TABLE example")
    await ctx.db.run_ddl(ddl=ddl)
    await ctx.db.run_ddl(**options)
    await ctx.other.run_ddl(ddl)
    await ctx.db.execute(ddl="not a query argument")
"""
    )
    assert not run_engine([path], Config()).diagnostics
    result = run_engine([path], Config(sql_driver_receivers=["ctx.db"]))
    assert not (result.parse_errors or result.internal_errors)
    assert [item.line for item in result.diagnostics] == [3, 4, 6]


def test_ddl_requires_a_known_engine_in_scope(tmp_path: Path) -> None:
    path = tmp_path / "engines.py"
    path.write_text(
        """from piccolo.engine.postgres import PostgresEngine as PG
from piccolo.engine import Engine, SQLiteEngine
from piccolo.engine.cockroach import CockroachEngine
from other import engine_finder

db = PG()
db.run_ddl(make_sql())
SQLiteEngine().run_ddl(ddl=make_sql())
engine_finder().run_ddl(make_sql())

async def migrate(db: Engine, replica: CockroachEngine):
    await db.run_ddl(sql)
    await replica.run_ddl(ddl=sql)

async def unrelated(db):
    engine = FakeEngine()
    await db.run_ddl(sql)
    await engine.run_ddl(sql)
    await fake.engine_finder().run_ddl(sql)
"""
    )
    result = run_engine([path], Config())
    assert not (result.parse_errors or result.internal_errors)
    assert [item.line for item in result.diagnostics] == [7, 8, 12, 13]


def test_ddl_imports_and_receivers_do_not_leak_across_scopes(tmp_path: Path) -> None:
    path = tmp_path / "service.py"
    path.write_text(
        """import piccolo.engine as pe

class Service:
    async def migrate(self, db: pe.Engine):
        engine = pe.engine_finder()
        await engine.run_ddl(ddl=make_sql())
        await db.run_ddl(make_sql())

async def migrate():
    from piccolo.engine.finder import engine_finder
    db = engine_finder()
    await db.run_ddl(make_sql())

async def unrelated(pe):
    db = pe.engine_finder()
    await db.run_ddl(make_sql())
    engine_finder().run_ddl(make_sql())

def ambiguous():
    db = pe.SQLiteEngine()
    db = replacement()
    db.run_ddl(make_sql())
"""
    )
    result = run_engine([path], Config())
    assert not (result.parse_errors or result.internal_errors)
    assert sorted(item.line for item in result.diagnostics) == [6, 7, 12]


def test_only_explicit_receivers_when_piccolo_is_disabled(tmp_path: Path) -> None:
    path = tmp_path / "disabled.py"
    path.write_text(
        """from piccolo.engine import engine_finder
engine_finder().run_ddl(sql)
ctx.db.run_ddl(sql)
"""
    )
    config = Config(piccolo_modules=[], sql_driver_receivers=["ctx.db"])
    result = run_engine([path], config)
    assert not (result.parse_errors or result.internal_errors)
    assert [item.line for item in result.diagnostics] == [3]


@pytest.mark.parametrize(
    "snippet",
    [
        # Independent sibling and nested bindings leave the owner unchanged.
        """def outer():
    def register():
        db = engine_finder()
        class Helper:
            db = Mock()
        echo = lambda db: db
        values = [db for db in items]
        return db.run_ddl(label())  # reported""",
        # Defaults and decorators use the enclosing scope before parameters exist.
        """db = engine_finder()
@decorate(db.run_ddl(label()))  # reported
def callback(db=db.run_ddl(label())):  # reported
    return db.run_ddl(label())
fn = lambda db=db.run_ddl(label()): (  # reported
    db.run_ddl(label())
)""",
        # Only deferred bodies can use the later module binding.
        """@decorate(db.run_ddl(label()))
def callback(value=db.run_ddl(label())):
    return db.run_ddl(label())  # reported
fn = lambda value=db.run_ddl(label()): (
    db.run_ddl(label())  # reported
)
result = (lambda: db.run_ddl(label()))()
class Task:
    result = db.run_ddl(label())
db = engine_finder()""",
        # A factory must itself be available when the engine is constructed.
        """db = find()
def callback():
    db.run_ddl(label())
    find().run_ddl(label())  # reported
from piccolo.engine import engine_finder as find""",
        # Method defaults use class locals. Method bodies skip the class.
        """db = engine_finder()
class Service:
    db = Mock()
    def run(self, value=db.run_ddl(label())):
        return db.run_ddl(label())  # reported""",
        """class Service:
    db = engine_finder()
    def run(self, value=db.run_ddl(label())):  # reported
        return db.run_ddl(label())
db = Mock()""",
        # Local and conditional bindings block fallback to a global engine.
        """db = engine_finder()
def callback():
    db.run_ddl(label())
    db = Mock()
def conditional():
    if flag:
        db = Mock()
    db.run_ddl(label())
values = [db.run_ddl(label()) for db in items]
values = [db for db in db.run_ddl(label())]  # reported""",
        # Declarations alone do not rebind an engine.
        """db = engine_finder()
def callback():
    global db
    return db.run_ddl(label())  # reported""",
        """db = engine_finder()
def replace():
    global db
    db = Mock()
def callback():
    return db.run_ddl(label())""",
        """def outer():
    db = engine_finder()
    class Service:
        db = Mock()
        def replace(self):
            nonlocal db
            db = Mock()
    return db.run_ddl(label())""",
        """def outer():
    db = Mock()
    def replace():
        nonlocal db
        db = engine_finder()
        return db.run_ddl(label())""",
    ],
)
def test_ddl_receiver_scope(tmp_path: Path, snippet: str) -> None:
    path = tmp_path / "scope.py"
    source = (
        "from piccolo.engine import engine_finder\n"
        "from unittest.mock import Mock\n"
        "def label(): return 'sample'\n"
        f"{snippet}\n"
    )
    path.write_text(source)
    result = run_engine([path], Config())
    assert not (result.parse_errors or result.internal_errors)
    assert sorted(item.line for item in result.diagnostics) == [
        i
        for i, line in enumerate(source.splitlines(), 1)
        if line.endswith("# reported")
    ]
