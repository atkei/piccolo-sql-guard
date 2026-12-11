from pathlib import Path

from piccolo_sql_guard.config import Config
from piccolo_sql_guard.engine import run_engine


def test_scan_reports_parse_errors(tmp_path: Path) -> None:
    broken = tmp_path / "broken.py"
    broken.write_text("def broken(:\n    pass\n")

    result = run_engine([broken], Config())

    assert result.parse_errors
    assert "syntax error" in result.parse_errors[0]
    assert result.files_scanned == 1


def test_source_roots_use_package_boundary(tmp_path: Path) -> None:
    import piccolo_sql_guard.engine as engine

    src = tmp_path / "src"
    pkg = src / "app" / "services"
    pkg.mkdir(parents=True)
    (src / "app" / "__init__.py").write_text("")
    (pkg / "__init__.py").write_text("")
    file_path = pkg / "query.py"
    file_path.write_text("")

    roots = engine._infer_source_roots([file_path])

    assert roots == [src.resolve()]


def test_source_roots_use_scan_path_for_namespace_package(tmp_path: Path) -> None:
    import piccolo_sql_guard.engine as engine

    src = tmp_path / "src"
    namespace = src / "app" / "services"
    namespace.mkdir(parents=True)
    file_path = namespace / "query.py"
    file_path.write_text("")

    roots = engine._infer_source_roots([file_path], [str(src)])

    assert roots == [src.resolve()]


def test_source_roots_do_not_include_filesystem_root(tmp_path: Path) -> None:
    import piccolo_sql_guard.engine as engine

    file_path = tmp_path / "query.py"
    file_path.write_text("")

    roots = engine._infer_source_roots([file_path])

    assert file_path.parent.resolve() in roots
    assert all(root.parent != root for root in roots)
