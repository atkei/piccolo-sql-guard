from __future__ import annotations

from pathlib import Path

from piccolo_sql_guard.analysis.project_index import build_project_index


def _write(tmp_path: Path, rel: str, content: str) -> Path:
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content)
    return p


class TestProjectIndex:
    def test_register_module_fqn(self, tmp_path: Path) -> None:
        _write(tmp_path, "pkg/__init__.py", "")
        _write(tmp_path, "pkg/service.py", "X = 1\n")
        svc = tmp_path / "pkg" / "service.py"
        idx = build_project_index([svc], source_roots=[])
        fqns = idx.all_module_fqns()
        assert any("service" in fqn for fqn in fqns)

    def test_idempotent_register(self, tmp_path: Path) -> None:
        f = _write(tmp_path, "mod.py", "X = 1\n")
        idx = build_project_index([f, f], source_roots=[])
        assert len(idx.all_module_fqns()) == 1

    def test_parse_error_returns_stub(self, tmp_path: Path) -> None:
        f = _write(tmp_path, "broken.py", "def (:\n")
        build_project_index([f], source_roots=[])
        # Should not raise; module list may or may not include broken.py

    def test_source_root_fqn(self, tmp_path: Path) -> None:
        src = tmp_path / "src"
        _write(tmp_path, "src/app/__init__.py", "")
        f = _write(tmp_path, "src/app/mod.py", "X = 1\n")
        idx = build_project_index([f], source_roots=[src])
        fqns = idx.all_module_fqns()
        assert any(fqn == "app.mod" for fqn in fqns)
