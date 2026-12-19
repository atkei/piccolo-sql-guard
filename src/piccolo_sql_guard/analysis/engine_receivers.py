"""Resolve only the imports, factory calls and annotations used by run_ddl."""

from __future__ import annotations

import ast
from collections.abc import Iterator

_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)

# Public exports of piccolo.engine and their defining submodules.
_ENGINE_EXPORTS = {
    "Engine": "base",
    "PostgresEngine": "postgres",
    "SQLiteEngine": "sqlite",
    "CockroachEngine": "cockroach",
    "engine_finder": "finder",
}


class EngineReceivers:
    def __init__(self, tree: ast.Module, parents: dict[ast.AST, ast.AST]) -> None:
        self._parents = parents
        # Absence allows an outer lookup. None means a binding is ambiguous.
        self._bindings: dict[tuple[ast.AST, str], ast.AST | None] = {}
        self._globals: set[tuple[ast.AST, str]] = set()
        nonlocals: set[tuple[ast.AST, str]] = set()
        for node in parents:
            if isinstance(node, (ast.Global, ast.Nonlocal)):
                scope = next(self._scopes(node))
                if scope is not tree:
                    declarations = (
                        self._globals if isinstance(node, ast.Global) else nonlocals
                    )
                    declarations.update((scope, name) for name in node.names)
                continue
            name = _bound_name(node)
            if name is None:
                continue
            if isinstance(node, ast.arg):
                scope = parents[parents[node]]
            else:
                scope = next(self._scopes(node))
            key = scope, name
            self._bindings[key] = None if key in self._bindings else node

        # A declaration redirects reads. A write also invalidates the
        # referenced binding, never creating a second local engine.
        for scope, name in self._globals | nonlocals:
            if (scope, name) not in self._bindings:
                continue
            del self._bindings[scope, name]
            if (scope, name) in self._globals:
                self._bindings[tree, name] = None
                continue
            for outer in self._scopes(scope):
                key = outer, name
                if not isinstance(outer, _FUNCTIONS) or key in nonlocals:
                    continue
                if key in self._bindings:
                    self._bindings[key] = None
                    break

    def _scopes(self, node: ast.AST) -> Iterator[ast.AST]:
        """Yield lexical owners, innermost first, starting at the expression."""
        nested = False
        named_target = isinstance(self._parents.get(node), ast.NamedExpr)
        while node in self._parents:
            child, node = node, self._parents[node]
            if isinstance(node, ast.Module):
                yield node
            elif isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
                # Defaults, decorators, annotations and bases belong to the
                # defining scope. Only statements enter the new body.
                if not isinstance(child, ast.stmt):
                    continue
                if not nested or not isinstance(node, ast.ClassDef):
                    yield node
                nested = True
            elif isinstance(node, ast.Lambda) and child is node.body:
                yield node
                nested = True
            elif isinstance(node, ast.comprehension) and child is node.iter:
                # The first iterable runs outside the comprehension.
                expression = self._parents[node]
                if (
                    isinstance(expression, _COMPREHENSIONS)
                    and node is expression.generators[0]
                ):
                    node = expression
            elif isinstance(node, _COMPREHENSIONS) and not named_target:
                # Iteration variables are local. Assignment expressions bind outside.
                yield node
                nested = True

    def _defers_lookup(self, scope: ast.AST) -> bool:
        if isinstance(scope, ast.Lambda):
            parent = self._parents[scope]
            return not (isinstance(parent, ast.Call) and parent.func is scope)
        return isinstance(scope, (*_FUNCTIONS, ast.GeneratorExp))

    def _binding(self, name: ast.Name) -> str | ast.Call | ast.arg | None:
        """Apply source order until crossing into a deferred body's outer scope."""
        deferred = False
        global_only = False
        for scope in self._scopes(name):
            key = scope, name.id
            global_only = global_only or key in self._globals
            if (scope, "*") in self._bindings:
                return None
            if key not in self._bindings or (
                global_only and not isinstance(scope, ast.Module)
            ):
                deferred = deferred or self._defers_lookup(scope)
                continue
            binding = self._bindings[key]
            if binding is None:
                return None
            if isinstance(binding, ast.arg):
                args = self._parents[binding]
                if isinstance(args, ast.arguments) and binding in (
                    args.vararg,
                    args.kwarg,
                ):
                    return None
                return binding
            stmt = self._parents[binding]
            if not isinstance(stmt, ast.stmt) or self._parents.get(stmt) is not scope:
                return None
            end = stmt.end_lineno or stmt.lineno, stmt.end_col_offset or 0
            if not deferred and end > (name.lineno, name.col_offset):
                if isinstance(scope, ast.ClassDef):
                    # A class namespace only contains members defined so far.
                    global_only = True
                    continue
                return None
            return _direct_source(binding, stmt)
        return None

    def recognizes(self, receiver: ast.expr) -> bool:
        origin = self._binding(receiver) if isinstance(receiver, ast.Name) else receiver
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
        imported = self._binding(symbol)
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


def _bound_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return node.id
    if isinstance(node, ast.alias):
        return node.asname or node.name.split(".")[0]
    if isinstance(node, ast.arg):
        return node.arg
    if isinstance(
        node, (*_FUNCTIONS, ast.ClassDef, ast.ExceptHandler, ast.MatchAs, ast.MatchStar)
    ):
        return node.name
    if isinstance(node, ast.MatchMapping):
        return node.rest
    return None


def _direct_source(binding: ast.AST, stmt: ast.stmt) -> str | ast.Call | None:
    if isinstance(binding, ast.alias):
        if isinstance(stmt, ast.ImportFrom) and not stmt.level:
            return f"{stmt.module}.{binding.name}"
        if isinstance(stmt, ast.Import):
            return binding.name if binding.asname else binding.name.split(".")[0]
    if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and isinstance(
        stmt.value, ast.Call
    ):
        return stmt.value
    return None
