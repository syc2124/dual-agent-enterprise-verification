import json
from pathlib import Path

from dual_agent.case_io import load_manifest
from dual_agent.config import Settings
from dual_agent.evaluation import score_report
from dual_agent.generator import generate_dataset
from dual_agent.manual_baseline import (
    build_manual_baseline,
    build_manual_baseline_split,
    evaluate_manual_baseline,
    merge_manual_results,
)
from dual_agent.pipeline import run_case


def build_test_inputs(tmp_path: Path):
    data_dir = tmp_path / "test"
    case_dirs = generate_dataset(data_dir, 10, "TEST", 20261204)
    runs = []
    settings = Settings(
        api_key=None,
        model="offline-rules",
        base_url="https://api.deepseek.com",
        budget_cny=3.0,
        input_cny_per_mtok=2.0,
        output_cny_per_mtok=8.0,
        timeout_seconds=10.0,
    )
    for case_dir in case_dirs:
        manifest = load_manifest(case_dir / "case.json")
        report, _, run_dir = run_case(
            case_dir / "case.json",
            tmp_path / "runs",
            mode="offline",
            settings=settings,
        )
        runs.append(
            {
                "case_id": manifest.case_id,
                "scenario": manifest.scenario,
                "mode": "adaptive",
                "status": "success",
                "cost_cny": 0.0,
                "runtime_seconds": 1.0,
                "llm_calls": 1,
                "routing_triggered": False,
                "score": score_report(report, manifest.scenario),
                "run_dir": str(run_dir),
            }
        )
    summary_path = tmp_path / "summary.json"
    summary_path.write_text(
        json.dumps({"runs": runs, "modes": ["adaptive"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    return data_dir, summary_path


def test_manual_tool_hides_answer_key_and_builds_evaluation(tmp_path: Path) -> None:
    _, summary_path = build_test_inputs(tmp_path)
    template = Path(__file__).resolve().parents[1] / "app" / "manual_baseline_template.html"
    output = tmp_path / "manual.html"
    answer_key_path = tmp_path / "answer-key.json"

    build_manual_baseline(summary_path, template, output, answer_key_path)
    html = output.read_text(encoding="utf-8")
    answer_key = json.loads(answer_key_path.read_text(encoding="utf-8"))

    assert "expected_statuses" not in html
    assert "missing_authorization" not in html
    assert html.count('"caseId": "TEST-') == 10
    assert len(answer_key["cases"]) == 10

    cases = []
    for expected in answer_key["cases"]:
        cases.append(
            {
                "case_id": expected["case_id"],
                "duration_seconds": 60,
                "fields": {
                    field: {
                        "value": value,
                        "status": expected["expected_statuses"][field],
                    }
                    for field, value in expected["expected_values"].items()
                },
            }
        )
    result_path = tmp_path / "manual-results.json"
    result_path.write_text(
        json.dumps({"reviewer": "tester", "cases": cases}, ensure_ascii=False),
        encoding="utf-8",
    )
    analysis_path = tmp_path / "analysis.json"

    analysis = evaluate_manual_baseline(
        result_path,
        answer_key_path,
        summary_path,
        analysis_path,
        hourly_rate_cny=120.0,
    )

    assert analysis["caseCount"] == 10
    assert analysis["manual"]["statusAccuracy"] == 1.0
    assert analysis["manual"]["valueAccuracy"] == 1.0
    assert analysis["manual"]["unsupportedChanges"] == 0
    assert analysis_path.exists()
    assert analysis_path.with_suffix(".md").exists()


def test_split_manual_workflow_merges_two_reviewers(tmp_path: Path) -> None:
    _, summary_path = build_test_inputs(tmp_path)
    template = Path(__file__).resolve().parents[1] / "app" / "manual_baseline_template.html"
    pages, answer_key_path = build_manual_baseline_split(
        summary_path,
        template,
        tmp_path / "app",
        tmp_path / "manual" / "answer-key.json",
    )

    assert len(pages) == 2
    assert all(page.exists() for _, page in pages)
    answer_key = json.loads(answer_key_path.read_text(encoding="utf-8"))
    assert len(answer_key["evaluatedFields"]) == 7

    exports = []
    for reviewer, start in (("李欣锐", 0), ("张美雯", 5)):
        cases = []
        for expected in answer_key["cases"][start:start + 5]:
            cases.append(
                {
                    "case_id": expected["case_id"],
                    "reviewer": reviewer,
                    "duration_seconds": 60,
                    "fields": {
                        field: {
                            "value": expected["expected_values"][field],
                            "status": expected["expected_statuses"][field],
                        }
                        for field in answer_key["evaluatedFields"]
                    },
                }
            )
        export_path = tmp_path / f"{reviewer}.json"
        export_path.write_text(
            json.dumps({"reviewer": reviewer, "cases": cases}, ensure_ascii=False),
            encoding="utf-8",
        )
        exports.append(export_path)

    merged_path = tmp_path / "merged.json"
    merged = merge_manual_results(exports, merged_path)

    assert len(merged["cases"]) == 10
    assert merged["reviewer"] == "李欣锐、张美雯"
