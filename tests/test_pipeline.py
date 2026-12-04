import json
from pathlib import Path

from dual_agent.cli import main
from dual_agent.config import Settings
from dual_agent.generator import export_public_example
from dual_agent.pipeline import run_case


def test_offline_pipeline_writes_complete_outputs(tmp_path: Path) -> None:
    case_dir = export_public_example(tmp_path / "examples")
    settings = Settings(
        api_key=None,
        model="offline-rules",
        base_url="https://api.deepseek.com",
        budget_cny=3.0,
        input_cny_per_mtok=2.0,
        output_cny_per_mtok=8.0,
        timeout_seconds=10.0,
    )

    report, changes, run_dir = run_case(
        case_dir / "case.json",
        tmp_path / "runs",
        mode="offline",
        settings=settings,
    )

    assert report.summary.submitable == 19
    assert report.summary.needs_confirmation == 1
    assert report.summary.prohibited == 0
    assert changes.direct_write_allowed is False
    assert changes.export_mode == "simulation_only"
    for filename in (
        "extraction.json",
        "rule_findings.json",
        "routing.json",
        "llm_calls.json",
        "report.json",
        "report.md",
        "changes.json",
        "run_manifest.json",
    ):
        assert (run_dir / filename).exists()

    saved_report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    assert saved_report["case_id"] == "C-001"
    assert saved_report["summary"]["total"] == 20
    assert saved_report["routing"]["triggered"] is False


def test_cli_generate_example(tmp_path: Path, monkeypatch) -> None:
    import dual_agent.cli as cli

    monkeypatch.setattr(cli, "PROJECT_ROOT", tmp_path)
    assert main(["generate", "--example"]) == 0
    assert (tmp_path / "examples" / "C-001" / "case.json").exists()
