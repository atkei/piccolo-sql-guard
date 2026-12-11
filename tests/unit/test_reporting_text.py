from piccolo_sql_guard.models import Diagnostic, Location
from piccolo_sql_guard.reporting.text import render_text


def test_render_text() -> None:
    findings = [Diagnostic(Location("file.py", 1, 0, 1, 4), "use fixed SQL")]
    assert render_text(findings) == "file.py:1:0: use fixed SQL"


def test_render_no_findings() -> None:
    assert render_text([]) == ""
