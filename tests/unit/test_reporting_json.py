import json

from piccolo_sql_guard.models import Diagnostic, Location
from piccolo_sql_guard.reporting.json import render_json


def test_render_json() -> None:
    findings = [Diagnostic(Location("file.py", 1, 2, 1, 12), "use fixed SQL")]
    assert json.loads(render_json(findings)) == [
        {
            "path": "file.py",
            "line": 1,
            "column": 2,
            "end_line": 1,
            "end_column": 12,
            "message": "use fixed SQL",
            "severity": "error",
        }
    ]


def test_render_no_findings() -> None:
    assert json.loads(render_json([])) == []
