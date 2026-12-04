from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from .agents import HeuristicExtractor
from .case_io import load_archive, load_manifest, load_material_texts
from .evaluation import expected_statuses
from .experiment import summarize_records
from .models import FIELD_LABELS, FIELD_ORDER

DOCUMENT_LABELS = {
    "business_license": "营业执照",
    "business_premises_proof": "经营场所证明",
    "change_application": "变更申请书",
    "authorization_letter": "授权委托书",
}
MANUAL_CASE_IDS = tuple(f"TEST-{index:03d}" for index in range(1, 11))
CORE_FIELD_KEYS = (
    "company_name",
    "unified_social_credit_code",
    "business_address",
    "id_number",
    "contact_phone",
    "revenue",
    "statistical_period",
)
MANUAL_GROUPS = (
    ("李欣锐", MANUAL_CASE_IDS[:5]),
    ("张美雯", MANUAL_CASE_IDS[5:]),
)


def build_manual_baseline(
    summary_path: Path,
    template_path: Path,
    output_path: Path,
    answer_key_path: Path,
    *,
    case_ids: tuple[str, ...] = MANUAL_CASE_IDS,
    field_keys: tuple[str, ...] = tuple(FIELD_ORDER),
    reviewer_default: str = "李欣锐",
    session_id: str = "manual-baseline-v1",
) -> tuple[Path, Path]:
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    adaptive = {
        item["case_id"]: item
        for item in summary["runs"]
        if item["mode"] == "adaptive" and item["status"] == "success"
    }
    missing_ids = [case_id for case_id in case_ids if case_id not in adaptive]
    if missing_ids:
        raise ValueError(f"manual baseline cases missing from summary: {missing_ids}")

    cases = []
    answer_cases = []
    for index, case_id in enumerate(case_ids, 1):
        run = adaptive[case_id]
        run_dir = Path(run["run_dir"])
        run_manifest = json.loads(
            (run_dir / "run_manifest.json").read_text(encoding="utf-8")
        )
        case_path = Path(run_manifest["case_file"])
        manifest = load_manifest(case_path)
        archive = load_archive(case_path, manifest)
        material_texts = load_material_texts(case_path, manifest)
        materials = []
        present_materials = {
            str(material.document_type): material for material in manifest.materials
        }
        for document_type, label in DOCUMENT_LABELS.items():
            material = present_materials.get(document_type)
            if material is None:
                materials.append(
                    {
                        "id": document_type,
                        "label": label,
                        "text": "该材料未提供。",
                        "pageCount": 0,
                        "present": False,
                    }
                )
                continue
            text = material_texts[material.document_id]
            page_count = max(1, len(re.findall(r"--- PAGE \d+ ---", text)))
            materials.append(
                {
                    "id": material.document_id,
                    "label": label,
                    "text": text,
                    "pageCount": page_count,
                    "present": True,
                }
            )
        cases.append(
            {
                "caseId": case_id,
                "displayNumber": index,
                "taskType": manifest.task_type,
                "materials": materials,
                "archive": archive,
            }
        )
        extraction = HeuristicExtractor().extract(manifest, material_texts, archive)
        expected = expected_statuses(run["scenario"])
        answer_cases.append(
            {
                "case_id": case_id,
                "scenario": run["scenario"],
                "expected_values": {
                    field: extraction.fields[field].value
                    for field in FIELD_ORDER
                },
                "expected_statuses": {
                    field: str(expected[field]) for field in FIELD_ORDER
                },
            }
        )

    payload = {
        "schemaVersion": "1.0",
        "title": "人工核验基线",
        "reviewerDefault": reviewer_default,
        "sessionId": session_id,
        "fields": [
            {"key": field, "label": FIELD_LABELS[field]}
            for field in field_keys
        ],
        "cases": cases,
    }
    template = template_path.read_text(encoding="utf-8")
    if "__MANUAL_DATA__" not in template:
        raise ValueError("manual template is missing __MANUAL_DATA__")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        template.replace(
            "__MANUAL_DATA__",
            json.dumps(payload, ensure_ascii=False, indent=2).replace("</", "<\\/"),
        ),
        encoding="utf-8",
    )
    answer_key = {
        "schemaVersion": "1.0",
        "generatedAt": datetime.now().astimezone().isoformat(),
        "sourceSummary": str(summary_path.resolve()),
        "caseIds": list(case_ids),
        "evaluatedFields": list(field_keys),
        "cases": answer_cases,
    }
    answer_key_path.parent.mkdir(parents=True, exist_ok=True)
    answer_key_path.write_text(
        json.dumps(answer_key, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_path, answer_key_path


def build_manual_baseline_split(
    summary_path: Path,
    template_path: Path,
    output_dir: Path,
    answer_key_path: Path,
) -> tuple[list[tuple[str, Path]], Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    pages: list[tuple[str, Path]] = []
    subset_keys: list[dict] = []
    for index, (reviewer, case_ids) in enumerate(MANUAL_GROUPS, 1):
        suffix = "li" if index == 1 else "zhang"
        page_path = output_dir / (
            "manual_baseline.html" if index == 1 else "manual_baseline_zhang.html"
        )
        subset_key_path = answer_key_path.parent / f"answer-key-{suffix}.json"
        _, key_path = build_manual_baseline(
            summary_path,
            template_path,
            page_path,
            subset_key_path,
            case_ids=case_ids,
            field_keys=CORE_FIELD_KEYS,
            reviewer_default=reviewer,
            session_id=f"manual-core-{suffix}",
        )
        subset_keys.append(json.loads(key_path.read_text(encoding="utf-8")))
        pages.append((reviewer, page_path))
    combined = {
        "schemaVersion": "1.0",
        "generatedAt": datetime.now().astimezone().isoformat(),
        "sourceSummary": str(summary_path.resolve()),
        "caseIds": list(MANUAL_CASE_IDS),
        "evaluatedFields": list(CORE_FIELD_KEYS),
        "cases": [
            case
            for subset in subset_keys
            for case in subset["cases"]
        ],
    }
    answer_key_path.parent.mkdir(parents=True, exist_ok=True)
    answer_key_path.write_text(
        json.dumps(combined, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return pages, answer_key_path


def merge_manual_results(
    input_paths: list[Path],
    output_path: Path,
) -> dict:
    records: dict[str, dict] = {}
    reviewers: list[str] = []
    for path in input_paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        reviewer = payload.get("reviewer")
        if reviewer and reviewer not in reviewers:
            reviewers.append(reviewer)
        for case in payload.get("cases", []):
            case_id = case["case_id"]
            if case_id in records:
                raise ValueError(f"duplicate manual case across exports: {case_id}")
            records[case_id] = case
    missing = sorted(set(MANUAL_CASE_IDS) - set(records))
    extra = sorted(set(records) - set(MANUAL_CASE_IDS))
    if missing or extra:
        raise ValueError(
            f"merged manual results do not cover all cases; missing={missing}, extra={extra}"
        )
    merged = {
        "schemaVersion": "1.0",
        "reviewer": "、".join(reviewers),
        "exportedAt": datetime.now().astimezone().isoformat(),
        "cases": sorted(records.values(), key=lambda item: item["case_id"]),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return merged


def evaluate_manual_baseline(
    result_path: Path,
    answer_key_path: Path,
    model_summary_path: Path,
    output_path: Path,
    *,
    hourly_rate_cny: float = 100.0,
) -> dict:
    results = json.loads(result_path.read_text(encoding="utf-8"))
    answer_key = json.loads(answer_key_path.read_text(encoding="utf-8"))
    model_summary = json.loads(model_summary_path.read_text(encoding="utf-8"))
    expected_cases = {item["case_id"]: item for item in answer_key["cases"]}
    evaluated_fields = answer_key.get("evaluatedFields", FIELD_ORDER)
    records = {item["case_id"]: item for item in results.get("cases", [])}
    missing = sorted(set(expected_cases) - set(records))
    extra = sorted(set(records) - set(expected_cases))
    if missing or extra:
        raise ValueError(
            f"manual result case mismatch; missing={missing}, extra={extra}"
        )

    status_correct = 0
    status_total = 0
    value_correct = 0
    value_total = 0
    unsupported_changes = 0
    expected_non_submitable = 0
    per_case = []
    reviewer_metrics: dict[str, dict[str, int]] = {}
    for case_id in answer_key["caseIds"]:
        expected = expected_cases[case_id]
        record = records[case_id]
        case_status_correct = 0
        case_value_correct = 0
        case_unsupported = 0
        reviewer = record.get("reviewer") or "未填写"
        metrics = reviewer_metrics.setdefault(
            reviewer,
            {
                "status_correct": 0,
                "status_total": 0,
                "value_correct": 0,
                "value_total": 0,
                "seconds": 0,
                "cases": 0,
            },
        )
        metrics["cases"] += 1
        metrics["seconds"] += record.get("duration_seconds") or 0
        for field in evaluated_fields:
            status_total += 1
            metrics["status_total"] += 1
            submitted = record.get("fields", {}).get(field, {})
            actual_status = submitted.get("status")
            expected_status = expected["expected_statuses"][field]
            if actual_status == expected_status:
                status_correct += 1
                case_status_correct += 1
                metrics["status_correct"] += 1
            if expected_status != "submitable":
                expected_non_submitable += 1
                if actual_status == "submitable":
                    unsupported_changes += 1
                    case_unsupported += 1
            actual_value = _normalize_value(submitted.get("value"))
            expected_value = _normalize_value(expected["expected_values"][field])
            value_total += 1
            metrics["value_total"] += 1
            if actual_value == expected_value:
                value_correct += 1
                case_value_correct += 1
                metrics["value_correct"] += 1
        per_case.append(
            {
                "case_id": case_id,
                "reviewer": reviewer,
                "duration_seconds": record.get("duration_seconds"),
                "status_accuracy": round(case_status_correct / len(evaluated_fields), 4),
                "value_accuracy": round(case_value_correct / len(evaluated_fields), 4),
                "unsupported_changes": case_unsupported,
            }
        )

    total_seconds = sum(item.get("duration_seconds") or 0 for item in records.values())
    manual_labour_cost = total_seconds / 3600 * hourly_rate_cny
    selected_case_ids = set(answer_key["caseIds"])
    model_records = {
        mode: [
            item for item in model_summary["runs"]
            if item["mode"] == mode
            and item["case_id"] in selected_case_ids
            and item["status"] == "success"
        ]
        for mode in ("single", "dual", "adaptive")
    }
    model_comparison = {
        mode: summarize_records(items) for mode, items in model_records.items()
    }
    per_reviewer = {
        reviewer: {
            "cases": data["cases"],
            "statusAccuracy": round(data["status_correct"] / data["status_total"], 4),
            "valueAccuracy": round(data["value_correct"] / data["value_total"], 4),
            "averageSeconds": round(data["seconds"] / data["cases"], 2),
        }
        for reviewer, data in reviewer_metrics.items()
    }
    analysis = {
        "generatedAt": datetime.now().astimezone().isoformat(),
        "reviewer": results.get("reviewer"),
        "caseCount": len(records),
        "hourlyRateCny": hourly_rate_cny,
        "manual": {
            "statusAccuracy": round(status_correct / status_total, 4) if status_total else None,
            "valueAccuracy": round(value_correct / value_total, 4) if value_total else None,
            "unsupportedChanges": unsupported_changes,
            "unsupportedChangeRate": (
                round(unsupported_changes / expected_non_submitable, 4)
                if expected_non_submitable else 0.0
            ),
            "totalSeconds": round(total_seconds, 2),
            "averageSeconds": round(total_seconds / len(records), 2),
            "estimatedLabourCostCny": round(manual_labour_cost, 4),
            "averageLabourCostCny": round(manual_labour_cost / len(records), 4),
        },
        "models": model_comparison,
        "perCase": per_case,
        "perReviewer": per_reviewer,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    markdown_path = output_path.with_suffix(".md")
    markdown_path.write_text(
        render_manual_analysis(analysis),
        encoding="utf-8",
    )
    return analysis


def render_manual_analysis(analysis: dict) -> str:
    manual = analysis["manual"]
    lines = [
        "# 人工基线与模型对照",
        "",
        f"- 核验人员：{analysis.get('reviewer') or '未提供'}",
        f"- 案例数：{analysis['caseCount']}",
        f"- 人工小时成本假设：¥{analysis['hourlyRateCny']:.2f}",
        "",
        "## 汇总",
        "",
        "| 方案 | 字段状态准确率 | 字段值准确率 | 无依据变更 | 平均耗时 | 平均成本 |",
        "|---|---:|---:|---:|---:|---:|",
        f"| 人工 | {manual['statusAccuracy']:.1%} | {manual['valueAccuracy']:.1%} | "
        f"{manual['unsupportedChanges']} | {manual['averageSeconds']:.2f}s | "
        f"¥{manual['averageLabourCostCny']:.4f} |",
    ]
    for mode, data in analysis["models"].items():
        lines.append(
            f"| {mode} | {_format_percent(data['field_accuracy'])} | 不适用 | 0 | "
            f"{_format_number(data['average_runtime_seconds'], 's')} | "
            f"{_format_money(data['average_cost_cny'])} |"
        )
    if analysis.get("perReviewer"):
        lines.extend(
            [
                "",
                "## 按核验人员",
                "",
                "| 核验人员 | 案例数 | 状态准确率 | 字段值准确率 | 平均耗时 |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for reviewer, data in analysis["perReviewer"].items():
            lines.append(
                f"| {reviewer} | {data['cases']} | {data['statusAccuracy']:.1%} | "
                f"{data['valueAccuracy']:.1%} | {data['averageSeconds']:.2f}s |"
            )
    lines.extend(
        [
            "",
            "## 逐案例",
            "",
            "| 案例 | 耗时 | 状态准确率 | 字段值准确率 | 无依据变更 |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for item in analysis["perCase"]:
        lines.append(
            f"| {item['case_id']} | {item['duration_seconds']:.2f}s | "
            f"{item['status_accuracy']:.1%} | {item['value_accuracy']:.1%} | "
            f"{item['unsupported_changes']} |"
        )
    lines.append("")
    return "\n".join(lines)


def _normalize_value(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).strip().split())


def _format_percent(value: float | None) -> str:
    return f"{value:.1%}" if value is not None else "—"


def _format_number(value: float | None, suffix: str = "") -> str:
    return f"{value:.2f}{suffix}" if value is not None else "—"


def _format_money(value: float | None) -> str:
    return f"¥{value:.4f}" if value is not None else "—"
