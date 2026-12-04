from pathlib import Path


def test_generated_report_is_self_contained() -> None:
    project_root = Path(__file__).resolve().parents[1]
    report = (project_root / "app" / "report.html").read_text(encoding="utf-8")

    assert "__REPORT_DATA__" not in report
    assert "TEST-001" in report
    assert "TEST-004" in report
    assert '<script src=' not in report
    assert '<link rel="stylesheet"' not in report
    assert "http://" not in report
    assert "https://" not in report
