from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .case_io import load_manifest
from .config import Settings
from .evaluation import score_report
from .freeze import verify_frozen_dataset
from .pipeline import run_case


def run_experiment(
    case_paths: list[Path],
    modes: list[str],
    output_root: Path,
    *,
    budget_per_case_cny: float = 3.0,
    budget_total_per_mode_cny: float = 3.0,
    freeze_manifest: Path | None = None,
) -> tuple[Path, dict]:
    if not case_paths:
        raise ValueError("at least one case is required")
    experiment_id = datetime.now().astimezone().strftime("experiment-%Y%m%d-%H%M%S")
    experiment_dir = output_root / experiment_id
    experiment_dir.mkdir(parents=True, exist_ok=False)
    runs_dir = experiment_dir / "runs"
    freeze_metadata = None
    if freeze_manifest is not None:
        data_dir = case_paths[0].resolve().parent.parent
        freeze_metadata = verify_frozen_dataset(data_dir, freeze_manifest.resolve())
        if freeze_metadata["case_count"] != len(case_paths):
            raise ValueError(
                "experiment case count does not match the frozen dataset: "
                f"{len(case_paths)} != {freeze_metadata['case_count']}"
            )
    base = Settings.from_env()
    settings = Settings(
        api_key=base.api_key,
        model=base.model,
        base_url=base.base_url,
        budget_cny=budget_per_case_cny,
        input_cny_per_mtok=base.input_cny_per_mtok,
        output_cny_per_mtok=base.output_cny_per_mtok,
        timeout_seconds=base.timeout_seconds,
    )
    run_records: list[dict] = []
    spent_by_mode: dict[str, float] = defaultdict(float)

    for case_path in case_paths:
        manifest = load_manifest(case_path.resolve())
        for mode in modes:
            print(f"RUN case={manifest.case_id} scenario={manifest.scenario} mode={mode}", flush=True)
            try:
                remaining_mode_budget = (
                    budget_total_per_mode_cny - spent_by_mode[mode]
                )
                if remaining_mode_budget <= 0:
                    raise RuntimeError(
                        f"batch budget exhausted for mode {mode}: "
                        f"spent ¥{spent_by_mode[mode]:.6f}"
                    )
                run_settings = replace(
                    settings,
                    budget_cny=min(budget_per_case_cny, remaining_mode_budget),
                )
                report, changes, run_dir = run_case(
                    case_path,
                    runs_dir,
                    mode=mode,
                    settings=run_settings,
                )
                spent_by_mode[mode] += report.estimated_cost_cny
                score = score_report(report, manifest.scenario)
                calls = json.loads((run_dir / "llm_calls.json").read_text(encoding="utf-8"))
                record = {
                    "case_id": manifest.case_id,
                    "scenario": manifest.scenario,
                    "mode": mode,
                    "status": "success",
                    "model": report.model,
                    "cost_cny": report.estimated_cost_cny,
                    "runtime_seconds": report.runtime_seconds,
                    "llm_calls": len(calls),
                    "routing_triggered": bool(report.routing and report.routing.triggered),
                    "routing_level": report.routing.risk_level if report.routing else None,
                    "routing_reasons": (
                        [reason.code for reason in report.routing.reasons]
                        if report.routing else []
                    ),
                    "summary": report.summary.model_dump(mode="json"),
                    "score": score,
                    "run_dir": str(run_dir),
                    "error": None,
                }
                print(
                    f"DONE case={manifest.case_id} mode={mode} "
                    f"cost={report.estimated_cost_cny:.6f} "
                    f"accuracy={score['field_accuracy']:.3f}",
                    flush=True,
                )
            except Exception as exc:
                record = {
                    "case_id": manifest.case_id,
                    "scenario": manifest.scenario,
                    "mode": mode,
                    "status": "failed",
                    "model": settings.model,
                    "cost_cny": 0.0,
                    "runtime_seconds": None,
                    "llm_calls": 0,
                    "routing_triggered": False,
                    "routing_level": None,
                    "routing_reasons": [],
                    "summary": None,
                    "score": None,
                    "run_dir": None,
                    "error": f"{type(exc).__name__}: {exc}",
                }
                print(
                    f"FAILED case={manifest.case_id} mode={mode} error={record['error']}",
                    flush=True,
                )
            run_records.append(record)

    aggregate = aggregate_results(run_records)
    summary = {
        "experiment_id": experiment_id,
        "created_at": datetime.now().astimezone().isoformat(),
        "model": settings.model,
        "budget_per_case_cny": budget_per_case_cny,
        "budget_total_per_mode_cny": budget_total_per_mode_cny,
        "budget_spent_by_mode_cny": {
            mode: round(spent_by_mode[mode], 8) for mode in modes
        },
        "freeze": freeze_metadata,
        "case_count": len(case_paths),
        "modes": modes,
        "runs": run_records,
        "aggregate": aggregate,
        "aggregate_by_scenario": aggregate_by_scenario(run_records),
    }
    (experiment_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_csv(experiment_dir / "summary.csv", run_records)
    (experiment_dir / "summary.md").write_text(
        render_summary_markdown(summary),
        encoding="utf-8",
    )
    return experiment_dir, summary


def resume_failed_experiment(
    experiment_dir: Path,
    data_dir: Path,
    freeze_manifest: Path,
    *,
    budget_per_case_cny: float = 3.0,
    budget_total_per_mode_cny: float = 3.0,
) -> tuple[Path, dict]:
    summary_path = experiment_dir / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    data_dir = data_dir.resolve()
    verify_frozen_dataset(data_dir, freeze_manifest.resolve())
    base = Settings.from_env()
    settings = Settings(
        api_key=base.api_key,
        model=base.model,
        base_url=base.base_url,
        budget_cny=budget_per_case_cny,
        input_cny_per_mtok=base.input_cny_per_mtok,
        output_cny_per_mtok=base.output_cny_per_mtok,
        timeout_seconds=base.timeout_seconds,
    )
    spent_by_mode: dict[str, float] = defaultdict(float)
    for record in summary["runs"]:
        if record["status"] == "success":
            spent_by_mode[record["mode"]] += record["cost_cny"]

    failed_records = [record for record in summary["runs"] if record["status"] == "failed"]
    for record in failed_records:
        case_id = record["case_id"]
        mode = record["mode"]
        case_path = data_dir / case_id / "case.json"
        previous_errors = list(record.get("previous_errors", []))
        if record.get("error"):
            previous_errors.append(record["error"])
        print(
            f"RETRY case={case_id} scenario={record['scenario']} mode={mode}",
            flush=True,
        )
        try:
            remaining_mode_budget = budget_total_per_mode_cny - spent_by_mode[mode]
            if remaining_mode_budget <= 0:
                raise RuntimeError(
                    f"batch budget exhausted for mode {mode}: "
                    f"spent ¥{spent_by_mode[mode]:.6f}"
                )
            run_settings = replace(
                settings,
                budget_cny=min(budget_per_case_cny, remaining_mode_budget),
            )
            report, changes, run_dir = run_case(
                case_path,
                experiment_dir / "runs",
                mode=mode,
                settings=run_settings,
            )
            spent_by_mode[mode] += report.estimated_cost_cny
            calls = json.loads((run_dir / "llm_calls.json").read_text(encoding="utf-8"))
            score = score_report(report, record["scenario"])
            record.update(
                {
                    "status": "success",
                    "model": report.model,
                    "cost_cny": report.estimated_cost_cny,
                    "runtime_seconds": report.runtime_seconds,
                    "llm_calls": len(calls),
                    "routing_triggered": bool(report.routing and report.routing.triggered),
                    "routing_level": report.routing.risk_level if report.routing else None,
                    "routing_reasons": (
                        [reason.code for reason in report.routing.reasons]
                        if report.routing else []
                    ),
                    "summary": report.summary.model_dump(mode="json"),
                    "score": score,
                    "run_dir": str(run_dir),
                    "error": None,
                    "previous_errors": previous_errors,
                    "retry_count": int(record.get("retry_count", 0)) + 1,
                }
            )
            print(
                f"DONE case={case_id} mode={mode} "
                f"cost={report.estimated_cost_cny:.6f} "
                f"accuracy={score['field_accuracy']:.3f}",
                flush=True,
            )
        except Exception as exc:
            record["previous_errors"] = previous_errors
            record["error"] = f"{type(exc).__name__}: {exc}"
            record["retry_count"] = int(record.get("retry_count", 0)) + 1
            print(f"FAILED case={case_id} mode={mode} error={record['error']}", flush=True)

    freeze_after = verify_frozen_dataset(data_dir, freeze_manifest.resolve())
    summary.update(
        {
            "retried_at": datetime.now().astimezone().isoformat(),
            "freeze_verified_after": True,
            "freeze_sha256_after": freeze_after["dataset_sha256"],
            "budget_spent_by_mode_cny": {
                mode: round(spent_by_mode[mode], 8) for mode in summary["modes"]
            },
            "aggregate": aggregate_results(summary["runs"]),
            "aggregate_by_scenario": aggregate_by_scenario(summary["runs"]),
            "attempts": [
                {
                    "case_id": record["case_id"],
                    "mode": record["mode"],
                    "status": record["status"],
                    "previous_errors": record.get("previous_errors", []),
                    "retry_count": record.get("retry_count", 0),
                }
                for record in summary["runs"]
                if record.get("retry_count")
            ],
        }
    )
    restart_existing = experiment_dir / "pre-retry-summary.json"
    if not restart_existing.exists():
        restart_existing.write_text(
            json.dumps(
                {
                    "note": "The original summary was overwritten by a controlled retry.",
                    "failed_case_modes": [
                        {"case_id": item["case_id"], "mode": item["mode"], "error": item["error"]}
                        for item in failed_records
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_csv(experiment_dir / "summary.csv", summary["runs"])
    (experiment_dir / "summary.md").write_text(
        render_summary_markdown(summary),
        encoding="utf-8",
    )
    return experiment_dir, summary


def aggregate_results(records: list[dict]) -> dict:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        grouped[record["mode"]].append(record)
    output: dict[str, dict] = {}
    for mode, mode_records in grouped.items():
        output[mode] = summarize_records(mode_records)
    return output


def summarize_records(mode_records: list[dict]) -> dict:
    successful = [record for record in mode_records if record["status"] == "success"]
    total_cost = sum(record["cost_cny"] for record in successful)
    total_runtime = sum(record["runtime_seconds"] or 0 for record in successful)
    total_matches = sum(record["score"]["exact_matches"] for record in successful)
    total_fields = sum(record["score"]["field_total"] for record in successful)
    target_fields = sum(len(record["score"]["target_fields"]) for record in successful)
    target_hits = sum(len(record["score"]["target_hits"]) for record in successful)
    total_calls = sum(record["llm_calls"] for record in successful)
    triggered = sum(record["routing_triggered"] for record in successful)
    return {
        "attempts": len(mode_records),
        "successes": len(successful),
        "failures": len(mode_records) - len(successful),
        "total_cost_cny": round(total_cost, 8),
        "average_cost_cny": round(total_cost / len(successful), 8) if successful else None,
        "average_runtime_seconds": round(total_runtime / len(successful), 3) if successful else None,
        "average_llm_calls": round(total_calls / len(successful), 3) if successful else None,
        "routing_trigger_rate": round(triggered / len(successful), 4) if successful else None,
        "field_accuracy": round(total_matches / total_fields, 4) if total_fields else None,
        "target_recall": round(target_hits / target_fields, 4) if target_fields else None,
        "false_prohibited": sum(
            record["score"]["false_prohibited_count"] for record in successful
        ),
    }


def aggregate_by_scenario(records: list[dict]) -> dict[str, dict[str, dict]]:
    grouped: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for record in records:
        grouped[record["mode"]][record["scenario"]].append(record)
    return {
        mode: {
            scenario: summarize_records(scenario_records)
            for scenario, scenario_records in sorted(scenario_group.items())
        }
        for mode, scenario_group in sorted(grouped.items())
    }


def write_csv(path: Path, records: list[dict]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "case_id",
                "scenario",
                "mode",
                "status",
                "model",
                "cost_cny",
                "runtime_seconds",
                "llm_calls",
                "routing_triggered",
                "routing_level",
                "routing_reasons",
                "field_accuracy",
                "target_recall",
                "false_prohibited",
                "run_dir",
                "error",
            ],
        )
        writer.writeheader()
        for record in records:
            score = record.get("score") or {}
            writer.writerow(
                {
                    "case_id": record["case_id"],
                    "scenario": record["scenario"],
                    "mode": record["mode"],
                    "status": record["status"],
                    "model": record["model"],
                    "cost_cny": record["cost_cny"],
                    "runtime_seconds": record["runtime_seconds"],
                    "llm_calls": record["llm_calls"],
                    "routing_triggered": record["routing_triggered"],
                    "routing_level": record["routing_level"],
                    "routing_reasons": "|".join(record["routing_reasons"]),
                    "field_accuracy": score.get("field_accuracy"),
                    "target_recall": score.get("target_recall"),
                    "false_prohibited": score.get("false_prohibited_count"),
                    "run_dir": record["run_dir"],
                    "error": record["error"],
                }
            )


def render_summary_markdown(summary: dict) -> str:
    lines = [
        f"# 实验汇总 {summary['experiment_id']}",
        "",
        f"- 模型：`{summary['model']}`",
        f"- 案例数：{summary['case_count']}",
        f"- 模式：{', '.join(summary['modes'])}",
        f"- 单案例预算上限：¥{summary['budget_per_case_cny']:.2f}",
        f"- 每种模式整批预算上限：¥{summary['budget_total_per_mode_cny']:.2f}",
        "",
    ]
    if summary.get("freeze"):
        freeze = summary["freeze"]
        lines.extend(
            [
                "## 测试集冻结",
                "",
                f"- 案例数：{freeze['case_count']}",
                f"- SHA-256：`{freeze['dataset_sha256']}`",
                f"- 场景分布：`{json.dumps(freeze['scenario_counts'], ensure_ascii=False)}`",
                "",
            ]
        )
    lines.extend(
        [
        "## 汇总指标",
        "",
        "| 模式 | 成功/尝试 | 平均模型调用 | 路由触发率 | 平均费用 | 平均耗时 | 字段状态准确率 | 异常召回率 | 误禁止字段 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for mode, aggregate in summary["aggregate"].items():
        lines.append(
            f"| {mode} | {aggregate['successes']}/{aggregate['attempts']} | "
            f"{aggregate['average_llm_calls'] or 0:.2f} | "
            f"{aggregate['routing_trigger_rate'] or 0:.2%} | "
            f"¥{aggregate['average_cost_cny'] or 0:.6f} | "
            f"{aggregate['average_runtime_seconds'] or 0:.2f}s | "
            f"{aggregate['field_accuracy'] or 0:.2%} | "
            f"{aggregate['target_recall'] or 0:.2%} | "
            f"{aggregate['false_prohibited']} |"
        )
    lines.extend(
        [
            "",
            "## 分场景结果",
            "",
            "| 模式 | 场景 | 成功/尝试 | 字段准确率 | 异常召回率 | 平均费用 | 路由触发率 |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
    )
    for mode, scenarios in summary["aggregate_by_scenario"].items():
        for scenario, aggregate in scenarios.items():
            lines.append(
                f"| {mode} | {scenario} | "
                f"{aggregate['successes']}/{aggregate['attempts']} | "
                f"{aggregate['field_accuracy'] or 0:.2%} | "
                f"{aggregate['target_recall'] or 0:.2%} | "
                f"¥{aggregate['average_cost_cny'] or 0:.6f} | "
                f"{aggregate['routing_trigger_rate'] or 0:.2%} |"
            )
    lines.extend(
        [
            "",
            "## 逐案例结果",
            "",
            "| 案例 | 场景 | 模式 | 状态 | 模型调用 | 触发路由 | 费用 | 耗时 | 准确率 | 异常召回 |",
            "|---|---|---|---|---:|---|---:|---:|---:|---:|",
        ]
    )
    for record in summary["runs"]:
        score = record.get("score") or {}
        lines.append(
            f"| {record['case_id']} | {record['scenario']} | {record['mode']} | "
            f"{record['status']} | {record['llm_calls']} | "
            f"{'yes' if record['routing_triggered'] else 'no'} | ¥{record['cost_cny']:.6f} | "
            f"{record['runtime_seconds'] or 0:.2f}s | "
            f"{score.get('field_accuracy', 0):.2%} | "
            f"{score.get('target_recall', 0):.2%} |"
        )
    lines.append("")
    return "\n".join(lines)
