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

It checks recognized `Table.raw()` and `QueryString()` calls. To include
direct database-driver calls, list the exact receiver expressions used by
your repository. For example:

```toml
[tool.piccolo-sql-guard]
sql_driver_receivers = ["connection", "transaction.connection"]
```

This checks SQL arguments to methods such as `execute`, `fetch`, and
`prepare` on those receivers, even in files that do not import Piccolo.
It deliberately does not guess arbitrary aliases or infer driver types.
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

This project uses `uv` for the local development environment and lockfile.
The package supports Python 3.11 through 3.15.

```bash
uv sync --extra dev
uv run --extra dev pytest
uv run --extra dev ruff check .
uv run --extra dev mypy src
```

## Configuration

`piccolo-sql-guard.toml` or `pyproject.toml`:

```toml
[tool.piccolo-sql-guard]
include = ["src"]
exclude = ["migrations", ".venv"]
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
