from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from piccolo_sql_guard.analysis.module_resolver import (
    ModuleImports,
    collect_module_imports,
    fqn_from_path,
)


@dataclass
class ClassEntry:
    """A discovered class and its bases."""

    fqn: str
    node: ast.ClassDef
    module_fqn: str
    base_names: list[str] = field(default_factory=list)


@dataclass
class ModuleEntry:
    """Parsed state for one module."""

    fqn: str
    path: Path
    tree: ast.Module
    imports: ModuleImports


@dataclass
class ProjectIndex:
    """Lazy cross-file registry of parsed modules and classes.

    Files are parsed on first access.  All ASTs are memoized for the lifetime
    of the run.
    """

    source_roots: list[Path] = field(default_factory=list)

    _modules: dict[str, ModuleEntry] = field(default_factory=dict)
    _classes: dict[str, ClassEntry] = field(default_factory=dict)
    _path_to_fqn: dict[Path, str] = field(default_factory=dict)
    _search_roots_cache: list[Path] | None = None
    _local_module_path_cache: dict[str, Path | None] = field(default_factory=dict)

    def register_file(self, path: Path) -> ModuleEntry:
        """Parse *path* and register all its top-level symbols."""
        resolved = path.resolve()
        if resolved in self._path_to_fqn:
            fqn = self._path_to_fqn[resolved]
            return self._modules[fqn]

        try:
            source = resolved.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(resolved))
        except (OSError, SyntaxError):
            # Return a stub so callers don't crash
            return self._register_stub(resolved)

        return self.register_parsed_file(resolved, tree)

    def register_parsed_file(self, path: Path, tree: ast.Module) -> ModuleEntry:
        """Register *path* using an already-parsed AST."""
        resolved = path.resolve()
        if resolved in self._path_to_fqn:
            fqn = self._path_to_fqn[resolved]
            return self._modules[fqn]

        fqn = fqn_from_path(resolved, self.source_roots)
        imports = collect_module_imports(tree, fqn)

        entry = ModuleEntry(
            fqn=fqn,
            path=resolved,
            tree=tree,
            imports=imports,
        )
        self._store_module_entry(resolved, entry)
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                class_fqn = f"{fqn}.{node.name}"
                self._classes[class_fqn] = ClassEntry(
                    fqn=class_fqn,
                    node=node,
                    module_fqn=fqn,
                    base_names=[
                        name for base in node.bases if (name := _base_name(base))
                    ],
                )
        return entry

    def get_module(self, fqn: str) -> ModuleEntry | None:
        return self._modules.get(fqn)

    def get_class(self, fqn: str) -> ClassEntry | None:
        return self._classes.get(fqn)

    def all_module_fqns(self) -> list[str]:
        return list(self._modules.keys())

    def _register_stub(self, resolved: Path) -> ModuleEntry:
        fqn = fqn_from_path(resolved, self.source_roots)
        stub_tree = ast.parse("", filename=str(resolved))
        entry = ModuleEntry(
            fqn=fqn,
            path=resolved,
            tree=stub_tree,
            imports=ModuleImports(fqn=fqn),
        )
        self._store_module_entry(resolved, entry)
        return entry

    def _store_module_entry(self, resolved: Path, entry: ModuleEntry) -> None:
        self._modules[entry.fqn] = entry
        self._path_to_fqn[resolved] = entry.fqn


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def build_project_index(
    paths: list[Path],
    source_roots: list[Path] | None = None,
) -> ProjectIndex:
    """Build a ProjectIndex by registering all given paths."""
    index = ProjectIndex(source_roots=source_roots or [])
    for path in paths:
        index.register_file(path)
    return index
