# piccolo-sql-guard

A community-maintained static checker for unsafe raw SQL construction in
[Piccolo](https://github.com/piccolo-orm/piccolo), an async Python ORM and query builder.

## Static SQL only

Pass a complete string literal, a uniquely bound literal constant, or an inline
conditional expression whose two branches both meet the check. Implicit adjacent Python string
literals are allowed; runtime concatenation, f-strings, formatting, helper
calls, mutable lookups, and unproven expressions are rejected. Bind dynamic
data as separate arguments. Where a query has several shapes, select a
complete template or use the ORM rather than assembling fragments.

The checker recognizes `Table.raw()`, `QueryString()` and, since 0.2.1,
Piccolo engine `run_ddl()` calls. It checks the first argument or `ddl=`.
The `in_pool` option controls execution. Migration callback registration
with `add_raw` or `add_raw_backwards` is left alone. Include the migration
files in the scan to check the SQL inside callbacks.

```python
from piccolo.engine import engine_finder

async def migrate():
    engine = engine_finder()
    if engine is None:
        raise RuntimeError("Missing database engine")
    await engine.run_ddl(ddl="CREATE TABLE example (id INT)", in_pool=False)
```

Default detection follows direct imports (including import aliases) from
`piccolo.engine` or the defining submodule. It recognizes `engine_finder()`,
`PostgresEngine()`, `SQLiteEngine()` and `CockroachEngine()` directly or
through a single, unconditional assignment. Parameters annotated directly
with an imported engine class, including `Engine`, also qualify.

Engine lookup follows lexical scope. A callback can refer to a module
engine defined later in the file. Defaults, decorators and class bodies
use the bindings available at definition time. The checker does not
simulate when callbacks are invoked.

For other receivers, including application-defined aliases such as
`ctx.db`, list the exact expressions used in your code:

```toml
[tool.piccolo-sql-guard]
sql_driver_receivers = ["connection", "transaction.connection", "ctx.db"]
```

This checks SQL arguments to methods such as `execute`, `fetch`, and
`prepare`, as well as `run_ddl`, on those receivers, even in files that do
not import Piccolo. A name like `engine` alone does not activate detection.
The checker does not follow reassignment, alias chains or wrapper factories.
Async SQL boundaries outside those recognized or configured must be
standardized or covered separately. Constants must be in the same file and
not shadowed or reassigned. A local constant must be assigned unconditionally
in the same function before the call; captured outer-function locals are not
supported.

## Quick start

```bash
pip install piccolo-sql-guard
piccolo-sql-guard src/
```

## Usage

```bash
piccolo-sql-guard [PATH ...]                  # scan paths
piccolo-sql-guard --format json src/          # JSON output
piccolo-sql-guard --statistics src/           # print file/violation counts
piccolo-sql-guard --profile src/              # print per-phase timing
piccolo-sql-guard --version
```

## Development

```bash
uv run --frozen --extra dev pytest
```

## Configuration

`piccolo-sql-guard.toml` or `pyproject.toml`:

```toml
[tool.piccolo-sql-guard]
include = ["src"]
exclude = ["build", ".venv"]
piccolo_modules = ["piccolo"]
output_format = "text"
```

## Limitations

`piccolo-sql-guard` is a best-effort static checker.  Dynamic dispatch, complex
container mutation, runtime imports, and values assembled outside the scanned
source tree may be treated as unknown or missed.  Treat a clean run as a lint
signal, not as proof that every raw SQL path is injection-safe.

## Exit codes

| Code | Meaning |
|------|---------|
| `0` | No violations |
| `1` | Violations found |
| `2` | Config or usage error |
| `3` | Internal checker error |
