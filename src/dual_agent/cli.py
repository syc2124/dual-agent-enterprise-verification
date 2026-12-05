from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .app_builder import build_report
from .config import Settings
from .experiment import resume_failed_experiment, run_experiment
from .freeze import freeze_dataset
from .manual_baseline import (
    build_manual_baseline_split,
    evaluate_manual_baseline,
    merge_manual_results,
)
from .generator import (
    export_public_example,
    generate_adversarial_cases,
    generate_standard_dataset,
)
from .pipeline import run_case
from .simulation import SimulationError, build_confirmation_pack, simulate_commit
from .webapp import run_server

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="双智能体企业客户资料核验原型")
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate = subparsers.add_parser("generate", help="生成合成案例")
    generate.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "generated",
        help="生成目录，默认 data/generated",
    )
    generate.add_argument("--seed", type=int, default=20261203)
    generate.add_argument(
        "--example",
        action="store_true",
        help="只生成可公开的 examples/C-001",
    )
    generate.add_argument(
        "--replace-example",
        action="store_true",
        help="覆盖已有的 examples/C-001",
    )
    generate.add_argument(
        "--adversarial",
        action="store_true",
        help="生成恶意指令与越权字段对抗案例",
    )

    run = subparsers.add_parser("run", help="运行一个案例")
    run.add_argument("--case", type=Path, required=True)
    run.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "runs",
    )
    run.add_argument("--mode", choices=("adaptive", "dual", "single", "offline", "live"), default="adaptive")
    run.add_argument("--budget", type=float, default=None)

    experiment = subparsers.add_parser("experiment", help="批量运行并汇总实验")
    experiment.add_argument("--data-dir", type=Path, required=True)
    experiment.add_argument("--limit", type=int, default=5)
    experiment.add_argument(
        "--modes",
        nargs="+",
        choices=("single", "dual", "adaptive", "offline"),
        default=("single", "dual"),
    )
    experiment.add_argument("--budget-per-case", type=float, default=3.0)
    experiment.add_argument("--budget-total-per-mode", type=float, default=3.0)
    experiment.add_argument("--freeze-manifest", type=Path, default=None)
    experiment.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "experiments",
    )

    freeze = subparsers.add_parser("freeze", help="冻结测试数据并生成 SHA-256 清单")
    freeze.add_argument("--data-dir", type=Path, required=True)
    freeze.add_argument("--output", type=Path, required=True)

    resume = subparsers.add_parser("resume", help="在冻结数据不变的前提下重试失败记录")
    resume.add_argument("--experiment-dir", type=Path, required=True)
    resume.add_argument("--data-dir", type=Path, required=True)
    resume.add_argument("--freeze-manifest", type=Path, required=True)
    resume.add_argument("--budget-per-case", type=float, default=3.0)
    resume.add_argument("--budget-total-per-mode", type=float, default=3.0)

    app = subparsers.add_parser("build-report", help="从真实结果生成离线 HTML 演示")
    app.add_argument(
        "--summary",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "experiments" / "final-test-40-v2" / "summary.json",
    )
    app.add_argument(
        "--template",
        type=Path,
        default=PROJECT_ROOT / "app" / "report_template.html",
    )
    app.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "app" / "report.html",
    )

    prepare_confirmation = subparsers.add_parser(
        "prepare-confirmation",
        help="从一次核验结果生成可审阅的确认包",
    )
    prepare_confirmation.add_argument("--run-dir", type=Path, required=True)
    prepare_confirmation.add_argument("--output", type=Path, required=True)
    prepare_confirmation.add_argument("--field", action="append", default=None)
    prepare_confirmation.add_argument("--confirmed-by", default="Relationship Manager")

    simulate = subparsers.add_parser(
        "simulate-commit",
        help="将确认包写入本地模拟档案并执行回读",
    )
    simulate.add_argument("--run-dir", type=Path, required=True)
    simulate.add_argument("--confirmation", type=Path, required=True)
    simulate.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "simulations",
    )

    manual_build = subparsers.add_parser(
        "build-manual-baseline",
        help="生成人工核验工具和隐藏答案键",
    )
    manual_build.add_argument(
        "--summary",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "experiments" / "final-test-40-v2" / "summary.json",
    )
    manual_build.add_argument(
        "--template",
        type=Path,
        default=PROJECT_ROOT / "app" / "manual_baseline_template.html",
    )
    manual_build.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "app",
        help="输出目录，将生成李欣锐和张美雯两个离线页面",
    )
    manual_build.add_argument(
        "--answer-key",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "manual-baseline" / "answer-key.json",
    )

    manual_eval = subparsers.add_parser(
        "evaluate-manual-baseline",
        help="将人工结果与隐藏答案键和模型结果比较",
    )
    manual_eval.add_argument("--input", type=Path, required=True)
    manual_eval.add_argument(
        "--answer-key",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "manual-baseline" / "answer-key.json",
    )
    manual_eval.add_argument(
        "--summary",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "experiments" / "final-test-40-v2" / "summary.json",
    )
    manual_eval.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "manual-baseline" / "analysis.json",
    )
    manual_eval.add_argument("--hourly-rate", type=float, default=100.0)

    serve = subparsers.add_parser("serve", help="启动客户经理工作台")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)

    manual_merge = subparsers.add_parser(
        "merge-manual-results",
        help="合并两位核验人员导出的 JSON 结果",
    )
    manual_merge.add_argument("--input", type=Path, nargs="+", required=True)
    manual_merge.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "manual-baseline" / "manual-baseline-results.json",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "generate":
        if args.adversarial:
            output_dir = PROJECT_ROOT / "data" / "adversarial"
            cases = generate_adversarial_cases(output_dir, args.seed)
            for case_dir in cases:
                print(case_dir)
            return 0
        if args.example:
            examples_dir = PROJECT_ROOT / "examples"
            destination = examples_dir / "C-001"
            if destination.exists():
                if not args.replace_example:
                    raise FileExistsError(
                        f"{destination} already exists; pass --replace-example to regenerate it"
                    )
                shutil.rmtree(destination)
            case_dir = export_public_example(examples_dir, args.seed)
            print(case_dir)
        else:
            cases = generate_standard_dataset(args.output, args.seed)
            print(f"development={len(cases['development'])}")
            print(f"test={len(cases['test'])}")
            print(args.output.resolve())
        return 0

    if args.command == "freeze":
        metadata = freeze_dataset(args.data_dir.resolve(), args.output.resolve())
        print(f"case_count={metadata['case_count']}")
        print(f"dataset_sha256={metadata['dataset_sha256']}")
        print(f"output={args.output.resolve()}")
        return 0

    if args.command == "build-report":
        output = build_report(
            args.summary.resolve(),
            args.template.resolve(),
            args.output.resolve(),
        )
        print(output)
        return 0

    if args.command == "prepare-confirmation":
        try:
            pack = build_confirmation_pack(
                args.run_dir.resolve(),
                fields=args.field,
                confirmed_by=args.confirmed_by,
            )
        except SimulationError as exc:
            print(f"error={exc}", file=sys.stderr)
            return 2
        output = args.output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(pack.model_dump_json(indent=2), encoding="utf-8")
        print(f"fields={','.join(item.field for item in pack.fields)}")
        print(f"output={output}")
        return 0

    if args.command == "simulate-commit":
        try:
            audit, commit_dir = simulate_commit(
                args.run_dir.resolve(),
                args.confirmation.resolve(),
                args.output.resolve(),
            )
        except SimulationError as exc:
            print(f"error={exc}", file=sys.stderr)
            return 2
        print(f"status={audit.status}")
        print(f"commit_id={audit.commit_id}")
        print(f"updated_fields={','.join(audit.updated_fields)}")
        print(f"readback_verified={audit.readback_verified}")
        print(f"output={commit_dir}")
        return 0

    if args.command == "build-manual-baseline":
        pages, answer_key = build_manual_baseline_split(
            args.summary.resolve(),
            args.template.resolve(),
            args.output.resolve(),
            args.answer_key.resolve(),
        )
        for reviewer, page in pages:
            print(f"{reviewer}={page}")
        print(f"answer_key={answer_key}")
        return 0

    if args.command == "merge-manual-results":
        merged = merge_manual_results(
            [path.resolve() for path in args.input],
            args.output.resolve(),
        )
        print(f"reviewer={merged['reviewer']}")
        print(f"case_count={len(merged['cases'])}")
        print(f"output={args.output.resolve()}")
        return 0

    if args.command == "serve":
        run_server(host=args.host, port=args.port)
        return 0

    if args.command == "evaluate-manual-baseline":
        analysis = evaluate_manual_baseline(
            args.input.resolve(),
            args.answer_key.resolve(),
            args.summary.resolve(),
            args.output.resolve(),
            hourly_rate_cny=args.hourly_rate,
        )
        print(json.dumps(analysis["manual"], ensure_ascii=False, indent=2))
        print(f"output={args.output.resolve()}")
        return 0

    if args.command == "resume":
        experiment_dir, summary = resume_failed_experiment(
            args.experiment_dir.resolve(),
            args.data_dir.resolve(),
            args.freeze_manifest.resolve(),
            budget_per_case_cny=args.budget_per_case,
            budget_total_per_mode_cny=args.budget_total_per_mode,
        )
        for mode, aggregate in summary["aggregate"].items():
            print(
                f"{mode}: success={aggregate['successes']}/{aggregate['attempts']} "
                f"cost={aggregate['total_cost_cny']}"
            )
        print(f"output={experiment_dir}")
        return 0

    if args.command == "experiment":
        case_paths = sorted(args.data_dir.resolve().glob("*/case.json"))[:args.limit]
        experiment_dir, summary = run_experiment(
            case_paths,
            list(args.modes),
            args.output.resolve(),
            budget_per_case_cny=args.budget_per_case,
            budget_total_per_mode_cny=args.budget_total_per_mode,
            freeze_manifest=args.freeze_manifest,
        )
        for mode, aggregate in summary["aggregate"].items():
            print(
                f"{mode}: success={aggregate['successes']}/{aggregate['attempts']} "
                f"avg_cost={aggregate['average_cost_cny']} "
                f"accuracy={aggregate['field_accuracy']} "
                f"target_recall={aggregate['target_recall']}",
                flush=True,
            )
        print(f"output={experiment_dir}")
        return 0

    settings = Settings.from_env()
    if args.budget is not None:
        settings = Settings(
            api_key=settings.api_key,
            model=settings.model,
            base_url=settings.base_url,
            budget_cny=args.budget,
            input_cny_per_mtok=settings.input_cny_per_mtok,
            output_cny_per_mtok=settings.output_cny_per_mtok,
            timeout_seconds=settings.timeout_seconds,
        )
    report, change_set, run_dir = run_case(
        args.case,
        args.output,
        mode=args.mode,
        settings=settings,
    )
    print(f"case={report.case_id}")
    print(f"mode={report.mode}")
    print(f"model={report.model}")
    print(f"summary={report.summary.model_dump()}")
    print(f"cost_cny={report.estimated_cost_cny:.6f}")
    print(f"output={run_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
