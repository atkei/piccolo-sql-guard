from __future__ import annotations

import ast

from piccolo_sql_guard.analysis.piccolo_imports import PiccoloScope
from piccolo_sql_guard.analysis.visitors import CallSiteCollector


def collect_call_sites(tree: ast.Module, scope: PiccoloScope) -> list[ast.Call]:
    collector = CallSiteCollector(scope)
    collector.visit(tree)
    return collector.call_sites
