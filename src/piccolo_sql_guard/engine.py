from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from piccolo_sql_guard.analysis.ast_parser import ParseError, parse_file
from piccolo_sql_guard.analysis.call_resolver import collect_call_sites
from piccolo_sql_guard.analysis.piccolo_imports import (
    build_piccolo_scope,
)
from piccolo_sql_guard.analysis.project_index import ProjectIndex
from piccolo_sql_guard.analysis.static_sql import check_static_sql
from piccolo_sql_guard.config import Config
from piccolo_sql_guard.models import Diagnostic


@dataclass
class EngineResult:
    diagnostics: list[Diagnostic] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)
    internal_errors: list[str] = field(default_factory=list)
    files_scanned: int = 0
    files_skipped: int = 0
    timing: dict[str, float] = field(default_factory=dict)


@dataclass
class _EngineContext:
    index: ProjectIndex
    expanded_modules: set[str] = field(default_factory=set)


def run_engine(
    files: list[Path],
    config: Config,
    source_paths: list[str] | None = None,
) -> EngineResult:
    result = EngineResult()
    source_roots = _infer_source_roots(files, source_paths or [])
    context = _EngineContext(index=ProjectIndex(source_roots=source_roots))
    started = time.perf_counter()
    for file_path in files:
        result.files_scanned += 1
        try:
            _analyze_file(file_path, config, result, context)
        except ParseError as e:
            result.parse_errors.append(str(e))
        except Exception as e:
            result.internal_errors.append(f"internal error processing {file_path}: {e}")
    result.timing["per_file"] = time.perf_counter() - started
    return result


def _infer_source_roots(
    files: list[Path],
    source_paths: list[str] | None = None,
) -> list[Path]:
    """Derive source roots from explicit scan paths and package boundaries."""
    explicit_roots = _roots_from_source_paths(source_paths or [])
    roots: set[Path] = set(explicit_roots)

    for path in files:
        leaf_parent = path.parent.resolve()

        package_root = _package_source_root(path)
        if package_root is not None:
            roots.add(package_root)
        elif not _is_under_any_root(path, explicit_roots):
            roots.add(leaf_parent)

    return sorted(_safe_source_roots(roots))


def _roots_from_source_paths(source_paths: list[str]) -> set[Path]:
    roots: set[Path] = set()
    for raw_path in source_paths:
        path = Path(raw_path)
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved.is_file():
            roots.add(resolved.parent)
        elif resolved.is_dir():
            roots.add(resolved)
    return roots


def _package_source_root(path: Path) -> Path | None:
    candidate = path.parent.resolve()
    package_parent: Path | None = None
    while True:
        try:
            is_package = (candidate / "__init__.py").exists()
        except OSError:
            break
        if not is_package:
            break
        package_parent = candidate.parent
        candidate = candidate.parent
    return package_parent


def _is_under_any_root(path: Path, roots: set[Path]) -> bool:
    try:
        resolved = path.resolve()
    except OSError:
        return False
    for root in roots:
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _safe_source_roots(roots: set[Path]) -> list[Path]:
    safe: list[Path] = []
    seen: set[Path] = set()
    for root in roots:
        try:
            resolved = root.resolve()
            exists = resolved.exists()
        except OSError:
            continue
        if not exists or resolved.parent == resolved or resolved in seen:
            continue
        safe.append(resolved)
        seen.add(resolved)
    return safe


def _expand_project_index(
    index: ProjectIndex,
    processed: set[str] | None = None,
) -> None:
    """Best-effort expansion: register local modules referenced by imports."""
    if processed is None:
        processed = set()
    queue = index.all_module_fqns()
    while queue:
        module_fqn = queue.pop()
        if module_fqn in processed:
            continue
        processed.add(module_fqn)
        module = index.get_module(module_fqn)
        if module is None:
            continue

        import_module_fqns = {b.source_fqn for b in module.imports.bindings}
        import_module_fqns.update(module.imports.star_imports)

        for imported_fqn in sorted(import_module_fqns):
            registered = _register_module_if_local(index, imported_fqn)
            if registered is not None and registered not in processed:
                queue.append(registered)


def _register_module_if_local(index: ProjectIndex, module_fqn: str) -> str | None:
    if index.get_module(module_fqn) is not None:
        return module_fqn

    cached_path = index._local_module_path_cache.get(module_fqn)
    if cached_path is not None:
        return index.register_file(cached_path).fqn
    if module_fqn in index._local_module_path_cache:
        return None

    parts = module_fqn.split(".")
    for root in _iter_search_roots(index):
        py_path = root.joinpath(*parts).with_suffix(".py")
        if py_path.exists():
            index._local_module_path_cache[module_fqn] = py_path
            return index.register_file(py_path).fqn
        pkg_init = root.joinpath(*parts, "__init__.py")
        if pkg_init.exists():
            index._local_module_path_cache[module_fqn] = pkg_init
            return index.register_file(pkg_init).fqn

    index._local_module_path_cache[module_fqn] = None
    return None


def _iter_search_roots(index: ProjectIndex) -> list[Path]:
    """Search declared roots and nested package roots for import resolution."""
    if index._search_roots_cache is not None:
        return index._search_roots_cache

    roots: list[Path] = []
    seen: set[Path] = set()
    max_depth = 3

    def add_root(path: Path) -> bool:
        try:
            resolved = path.resolve()
            exists = resolved.exists()
        except OSError:
            return False
        if resolved not in seen and exists:
            roots.append(resolved)
            seen.add(resolved)
            return True
        return False

    def walk_children(root: Path, depth: int) -> None:
        if depth >= max_depth:
            return
        try:
            children = sorted(root.iterdir())
        except OSError:
            return
        for child in children:
            try:
                is_package_dir = child.is_dir() and (child / "__init__.py").exists()
            except OSError:
                continue
            if not is_package_dir:
                continue
            added = add_root(child)
            if added:
                walk_children(child, depth + 1)

    for root in index.source_roots:
        if add_root(root):
            walk_children(root, depth=0)

    index._search_roots_cache = roots
    return roots


def _collect_imported_table_receivers(
    index: ProjectIndex,
    module_fqn: str,
    config: Config,
) -> set[str]:
    module = index.get_module(module_fqn)
    if module is None:
        return set()

    receivers: set[str] = set()
    for binding in module.imports.bindings:
        source_module_fqns = _iter_local_module_fqns(index, binding.source_fqn)
        for source_module_fqn in source_module_fqns:
            imported_class_fqn = f"{source_module_fqn}.{binding.original_name}"
            if _is_piccolo_table_class(
                imported_class_fqn,
                index,
                config.piccolo_modules,
                frozenset(),
            ):
                receivers.add(binding.local_name)
                break
    return receivers


def _is_piccolo_module_name(module: str, piccolo_modules: list[str]) -> bool:
    return any(module == m or module.startswith(m + ".") for m in piccolo_modules)


def _is_piccolo_table_class(
    class_fqn: str,
    index: ProjectIndex,
    piccolo_modules: list[str],
    visited: frozenset[str],
) -> bool:
    if class_fqn in visited:
        return False
    visited = visited | {class_fqn}

    cls = index.get_class(class_fqn)
    if cls is None:
        return False

    module = index.get_module(cls.module_fqn)
    for base_name in cls.base_names:
        if base_name == "Table":
            return True

        if module is not None:
            imported = module.imports.lookup(base_name)
            if imported is not None:
                if imported.original_name == "Table" and _is_piccolo_module_name(
                    imported.source_fqn, piccolo_modules
                ):
                    return True
                for source_module_fqn in _iter_local_module_fqns(
                    index, imported.source_fqn
                ):
                    imported_class_fqn = f"{source_module_fqn}.{imported.original_name}"
                    if _is_piccolo_table_class(
                        imported_class_fqn,
                        index,
                        piccolo_modules,
                        visited,
                    ):
                        return True

        same_module_base = f"{cls.module_fqn}.{base_name}"
        if _is_piccolo_table_class(
            same_module_base,
            index,
            piccolo_modules,
            visited,
        ):
            return True

    return False


def _iter_local_module_fqns(index: ProjectIndex, module_fqn: str) -> list[str]:
    """Resolve a logical import module to known local module FQNs."""
    resolved: list[str] = []
    seen: set[str] = set()

    def add(fqn: str) -> None:
        if fqn not in seen and index.get_module(fqn) is not None:
            resolved.append(fqn)
            seen.add(fqn)

    add(module_fqn)
    registered = _register_module_if_local(index, module_fqn)
    if registered is not None:
        add(registered)
    return resolved


def _analyze_file(
    file_path: Path,
    config: Config,
    result: EngineResult,
    context: _EngineContext,
) -> None:
    tree = parse_file(file_path)
    module = context.index.register_parsed_file(file_path, tree)
    _expand_project_index(context.index, context.expanded_modules)
    scope = build_piccolo_scope(tree, config.piccolo_modules)
    imported_tables = _collect_imported_table_receivers(
        context.index, module.fqn, config
    )
    scope.table_subclasses.update(imported_tables)
    has_piccolo = scope.has_piccolo_imports() or bool(imported_tables)
    if not has_piccolo and not config.sql_driver_receivers:
        result.files_skipped += 1
        return

    calls = collect_call_sites(tree, scope) if has_piccolo else []
    result.diagnostics.extend(
        check_static_sql(
            tree,
            calls,
            str(file_path),
            frozenset(config.sql_driver_receivers),
            check_piccolo_engines=scope.has_piccolo_imports(),
        )
    )
