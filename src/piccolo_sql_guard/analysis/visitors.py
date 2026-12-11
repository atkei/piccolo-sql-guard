from __future__ import annotations

import ast

from piccolo_sql_guard.analysis.piccolo_imports import PiccoloScope


class CallSiteCollector(ast.NodeVisitor):
    def __init__(self, scope: PiccoloScope) -> None:
        self.scope = scope
        self.call_sites: list[ast.Call] = []
        self._current_class: str | None = None

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        previous = self._current_class
        if node.name in self.scope.table_subclasses:
            self._current_class = node.name
        self.generic_visit(node)
        self._current_class = previous

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if self._is_querystring_call(func) or (
            isinstance(func, ast.Attribute)
            and func.attr == "raw"
            and self._is_table_receiver(func.value)
        ):
            self.call_sites.append(node)
        self.generic_visit(node)

    def _is_querystring_call(self, func: ast.expr) -> bool:
        if isinstance(func, ast.Name):
            return func.id in self.scope.querystring_names
        if isinstance(func, ast.Attribute) and func.attr == "QueryString":
            root = self._attribute_root(func.value)
            return root is not None and root in self.scope.querystring_attribute_roots
        return False

    def _attribute_root(self, expr: ast.expr) -> str | None:
        while isinstance(expr, ast.Attribute):
            expr = expr.value
        if isinstance(expr, ast.Name):
            return expr.id
        return None

    def _is_table_receiver(self, receiver: ast.expr) -> bool:
        if isinstance(receiver, ast.Name):
            if receiver.id in self.scope.table_subclasses:
                return True
            if receiver.id in ("self", "cls") and self._current_class is not None:
                return True
        return False
