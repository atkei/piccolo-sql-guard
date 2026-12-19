from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterable

from piccolo_sql_guard.models import Diagnostic, Location

_DRIVER_METHODS = frozenset(
    {
        "execute",
        "executemany",
        "fetch",
        "fetchrow",
        "fetchval",
        "prepare",
        "cursor",
        "run_ddl",
    }
)


def check_static_sql(
    tree: ast.Module,
    calls: Iterable[ast.Call],
    path: str,
    driver_receivers: frozenset[str],
    *,
    check_piccolo_engines: bool = True,
) -> list[Diagnostic]:
    bindings = _binding_counts(ast.walk(tree))
    constants = _static_constants(tree.body, bindings, set())
    # Preserve the stricter module-wide proof for globals. Local assignments can
    # instead ignore the bodies of unrelated functions and methods.
    module_nodes = set(ast.walk(tree))
    functions = list(_independent_functions(tree.body))
    for function in functions:
        module_nodes.discard(function.args)
        module_nodes.difference_update(
            arg
            for arg in ast.iter_child_nodes(function.args)
            if isinstance(arg, ast.arg)
        )
        for statement in function.body:
            module_nodes.difference_update(ast.walk(statement))
    module_bindings = _binding_counts(module_nodes)
    local_bindings: dict[ast.AST, Counter[str]] = {}
    engine_counts: dict[ast.AST, Counter[str]] = {tree: module_bindings}
    for function in functions if bindings else []:
        counts = _binding_counts(ast.walk(function))
        engine_counts[function] = counts
        # Do not prove a local that shadows a name bound outside the function.
        local_bindings[function] = Counter(
            {
                name: count
                for name, count in counts.items()
                if name not in module_bindings
            }
        )
    parents = {
        child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)
    }
    candidates: dict[ast.Call, ast.expr | None] = {
        call: _sql_argument(call) for call in calls
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        func = node.func
        if func.attr not in _DRIVER_METHODS:
            continue
        if func.attr == "cursor" and _is_cursor_construction(node):
            continue
        if (driver_receivers and ast.unparse(func.value) in driver_receivers) or (
            check_piccolo_engines
            and func.attr == "run_ddl"
            and _is_piccolo_engine(func.value, parents, engine_counts)
        ):
            candidates[node] = _sql_argument(node)

    return [
        Diagnostic(
            location=Location(
                path=path,
                line=node.lineno,
                column=node.col_offset,
                end_line=node.end_lineno or node.lineno,
                end_column=node.end_col_offset or node.col_offset,
            ),
            message=(
                "run_ddl requires a complete DDL literal, an unambiguous "
                "literal constant, or a choice between them"
                if _is_ddl(call)
                else "SQL must be a complete string literal, an unambiguous literal "
                "constant, or a choice between them; bind data separately"
            ),
        )
        for call, expr in candidates.items()
        if not _is_static(
            expr, _constants_at(call, parents, bindings, constants, local_bindings)
        )
        for node in [expr if expr is not None else call]
    ]


def _independent_functions(
    statements: Iterable[ast.stmt],
) -> Iterable[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Yield module functions and methods, without entering function bodies."""
    for statement in statements:
        if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield statement
        elif isinstance(statement, ast.ClassDef):
            yield from _independent_functions(statement.body)


# Public exports of piccolo.engine and their defining submodules.
_ENGINE_EXPORTS = {
    "Engine": "base",
    "PostgresEngine": "postgres",
    "SQLiteEngine": "sqlite",
    "CockroachEngine": "cockroach",
    "engine_finder": "finder",
}


def _engine_binding(
    name: ast.Name,
    parents: dict[ast.AST, ast.AST],
    counts: dict[ast.AST, Counter[str]],
) -> str | ast.Call | ast.arg | None:
    """Resolve one unambiguous import, constructor assignment or parameter."""
    node: ast.AST = name
    while node in parents:
        child, node = node, parents[node]
        if isinstance(node, ast.Lambda):
            return None
        # A method can use module imports through the enclosing class.
        if isinstance(node, ast.ClassDef) and not isinstance(
            child, (ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            return None
        if not isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if child not in node.body:
            continue
        if node not in counts:  # Nested function
            counts[node] = _binding_counts(ast.walk(node))
        count = counts[node][name.id]
        if not count:
            continue
        if count != 1:
            return None
        if not isinstance(node, ast.Module):
            args = node.args
            for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
                if arg.arg == name.id:
                    return arg
        return _engine_source(name.id, node.body[: node.body.index(child)])
    return None


def _engine_source(name: str, statements: list[ast.stmt]) -> str | ast.Call | None:
    for stmt in statements:
        if isinstance(stmt, ast.ImportFrom) and not stmt.level:
            for alias in stmt.names:
                if (alias.asname or alias.name) == name:
                    return f"{stmt.module}.{alias.name}"
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                root = alias.name.split(".")[0]
                if (alias.asname or root) == name:
                    return alias.name if alias.asname else root
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            if isinstance(stmt.value, ast.Call) and any(
                isinstance(t, ast.Name) and t.id == name for t in targets
            ):
                return stmt.value
    return None


def _is_piccolo_engine(
    receiver: ast.expr,
    parents: dict[ast.AST, ast.AST],
    counts: dict[ast.AST, Counter[str]],
) -> bool:
    origin = (
        _engine_binding(receiver, parents, counts)
        if isinstance(receiver, ast.Name)
        else receiver
    )
    if isinstance(origin, ast.Call):
        symbol: ast.expr | None = origin.func
    elif isinstance(origin, ast.arg):
        symbol = origin.annotation
    else:
        return False

    suffix = ""
    while isinstance(symbol, ast.Attribute):
        suffix = "." + symbol.attr + suffix
        symbol = symbol.value
    if not isinstance(symbol, ast.Name):
        return False
    imported = _engine_binding(symbol, parents, counts)
    if not isinstance(imported, str):
        return False
    module, _, name = (imported + suffix).rpartition(".")
    if isinstance(origin, ast.arg) and name == "engine_finder":
        return False
    if isinstance(origin, ast.Call) and name == "Engine":  # Abstract base
        return False
    return name in _ENGINE_EXPORTS and module in {
        "piccolo.engine",
        f"piccolo.engine.{_ENGINE_EXPORTS[name]}",
    }


def _is_cursor_construction(call: ast.Call) -> bool:
    # No SQL is passed by cursor() or sqlite3-style cursor(factory=...).
    # Continue checking positional queries and unknown/unpacked options.
    return not call.args and (
        not call.keywords
        or (len(call.keywords) == 1 and call.keywords[0].arg == "factory")
    )


def _is_ddl(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Attribute) and call.func.attr == "run_ddl"


def _sql_argument(call: ast.Call) -> ast.expr | None:
    # Starred arguments and unpacked keywords are not a statically known template.
    if call.args:
        return call.args[0]
    keys = {"ddl"} if _is_ddl(call) else {"sql", "query", "template"}
    return next((kw.value for kw in call.keywords if kw.arg in keys), None)


def _is_static(expr: ast.expr | None, names: set[str]) -> bool:
    if isinstance(expr, ast.Constant):
        return isinstance(expr.value, str)
    if isinstance(expr, ast.Name):
        return expr.id in names
    if isinstance(expr, ast.IfExp):
        return _is_static(expr.body, names) and _is_static(expr.orelse, names)
    return False


def _binding_counts(nodes: Iterable[ast.AST]) -> Counter[str]:
    """Count bindings conservatively across scopes, including shadowing."""
    bindings: Counter[str] = Counter()
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bindings[node.id] += 1
        elif isinstance(node, ast.arg):
            bindings[node.arg] += 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bindings[node.name] += 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bindings[alias.asname or alias.name.split(".")[0]] += 1
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    return Counter()
                bindings[alias.asname or alias.name] += 1
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
            if node.name:
                bindings[node.name] += 1
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bindings[node.rest] += 1
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bindings.update(node.names)

    return bindings


def _constants_at(
    call: ast.Call,
    parents: dict[ast.AST, ast.AST],
    bindings: Counter[str],
    module_names: set[str],
    local_bindings: dict[ast.AST, Counter[str]],
) -> set[str]:
    child: ast.AST = call
    while (parent := parents.get(child)) is not None:
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if child not in parent.body:
                break
            before = parent.body[: parent.body.index(child)]
            return _static_constants(
                before, local_bindings.get(parent, bindings), module_names
            )
        if isinstance(parent, (ast.Lambda, ast.ClassDef)):
            break
        child = parent
    return module_names


def _static_constants(
    statements: list[ast.stmt], bindings: Counter[str], inherited: set[str]
) -> set[str]:
    """Recognize unique, unconditional bindings preceding the query."""
    names = set(inherited)
    for statement in statements:
        value: ast.expr | None
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign):
            target, value = statement.target, statement.value
        else:
            continue
        if (
            isinstance(target, ast.Name)
            and bindings[target.id] == 1
            and _is_static(value, names)
        ):
            names.add(target.id)
    return names
