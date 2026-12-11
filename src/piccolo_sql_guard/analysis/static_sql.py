from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterable

from piccolo_sql_guard.models import Diagnostic, Location

_DRIVER_METHODS = frozenset(
    {"execute", "executemany", "fetch", "fetchrow", "fetchval", "prepare", "cursor"}
)


def check_static_sql(
    tree: ast.Module,
    calls: Iterable[ast.Call],
    path: str,
    driver_receivers: frozenset[str],
) -> list[Diagnostic]:
    bindings = _binding_counts(tree)
    constants = _static_constants(tree.body, bindings, set())
    parents = {
        child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)
    }
    candidates: dict[ast.Call, ast.expr | None] = {
        call: _sql_argument(call) for call in calls
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr in _DRIVER_METHODS
            and ast.unparse(func.value) in driver_receivers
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
                "SQL must be a complete string literal, an unambiguous literal "
                "constant, or a choice between them; bind data separately"
            ),
        )
        for call, expr in candidates.items()
        if not _is_static(expr, _constants_at(call, parents, bindings, constants))
        for node in [expr if expr is not None else call]
    ]


def _sql_argument(call: ast.Call) -> ast.expr | None:
    # Starred arguments and unpacked keywords are not a statically known template.
    if call.args:
        return call.args[0]
    return next(
        (kw.value for kw in call.keywords if kw.arg in {"sql", "query", "template"}),
        None,
    )


def _is_static(expr: ast.expr | None, names: set[str]) -> bool:
    if isinstance(expr, ast.Constant):
        return isinstance(expr.value, str)
    if isinstance(expr, ast.Name):
        return expr.id in names
    if isinstance(expr, ast.IfExp):
        return _is_static(expr.body, names) and _is_static(expr.orelse, names)
    return False


def _binding_counts(tree: ast.Module) -> Counter[str]:
    """Count bindings conservatively across scopes, including shadowing."""
    bindings: Counter[str] = Counter()
    for node in ast.walk(tree):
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
) -> set[str]:
    child: ast.AST = call
    while (parent := parents.get(child)) is not None:
        if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if child not in parent.body:
                break
            before = parent.body[: parent.body.index(child)]
            return _static_constants(before, bindings, module_names)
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
