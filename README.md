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

The checker recognizes `Table.raw()`, `QueryString()`, and Piccolo engine
`run_ddl()` calls. Include your migration files in the scan to check DDL
inside migration callbacks.

```python
async def migrate():
    from piccolo.engine import engine_finder

    engine = engine_finder()
    if engine is not None:
        await engine.run_ddl("CREATE TABLE example (id INT)")
```

For database connections or custom engine receivers, configure the exact
expressions to check:

```toml
[tool.piccolo-sql-guard]
sql_driver_receivers = ["connection", "ctx.db"]
```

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
