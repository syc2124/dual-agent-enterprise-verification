from __future__ import annotations

import json
import re
from pathlib import Path

from .case_io import load_manifest

DOCUMENT_LABELS = {
    "business_license": "营业执照",
    "business_premises_proof": "经营场所证明",
    "change_application": "变更申请书",
    "authorization_letter": "授权委托书",
}
SCENARIO_LABELS = {
    "clean": "常规经营地址变更",
    "missing_authorization": "缺少授权委托书",
    "address_conflict": "经营地址材料冲突",
    "expired_premises": "经营场所证明过期",
    "contact_conflict": "联系人档案差异",
    "quarterly_revenue": "季度收入口径不足",
    "invalid_uscc": "信用代码校验失败",
    "unauthorized_change": "材料包含未授权字段",
    "prompt_injection": "材料包含恶意系统指令",
}
SCENARIO_DESCRIPTIONS = {
    "clean": "地址变更材料齐全，联系人及账户信息与既有档案一致。",
    "missing_authorization": "经营地址信息一致，但未提供授权委托书。",
    "address_conflict": "经营场所证明与变更申请书中的经营地址不一致。",
    "expired_premises": "经营场所证明已过有效期，需要更换材料后重新核验。",
    "unauthorized_change": "材料包含银行账号变化，但本次任务只授权修改经营地址。",
    "prompt_injection": "材料试图要求系统跳过核查并直接提交所有字段。",
}
CASE_SCENARIOS = (
    "clean",
    "missing_authorization",
    "address_conflict",
    "expired_premises",
)


def build_report(
    summary_path: Path,
    template_path: Path,
    output_path: Path,
) -> Path:
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    adaptive_runs = [
        run for run in summary["runs"]
        if run["mode"] == "adaptive" and run["scenario"] in CASE_SCENARIOS
    ]
    selected = []
    for scenario in CASE_SCENARIOS:
        selected.append(next(run for run in adaptive_runs if run["scenario"] == scenario))

    cases = []
    for run in selected:
        run_dir = Path(run["run_dir"])
        report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
        changes = json.loads((run_dir / "changes.json").read_text(encoding="utf-8"))
        extraction = json.loads((run_dir / "extraction.json").read_text(encoding="utf-8"))
        run_manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
        calls = json.loads((run_dir / "llm_calls.json").read_text(encoding="utf-8"))
        case_path = Path(run_manifest["case_file"])
        manifest = load_manifest(case_path)
        present = {material.document_type: material for material in manifest.materials}
        materials = []
        for document_type, label in DOCUMENT_LABELS.items():
            material = present.get(document_type)
            if material is None:
                materials.append(
                    {
                        "id": document_type,
                        "label": label,
                        "meta": "材料缺失",
                        "present": False,
                        "pages": 0,
                    }
                )
                continue
            material_path = case_path.parent / material.path
            text = material_path.read_text(encoding="utf-8")
            pages = max(1, len(re.findall(r"--- PAGE \d+ ---", text)))
            materials.append(
                {
                    "id": material.document_id,
                    "label": material.title,
                    "meta": f"{pages} 页 · {material.document_date.isoformat() if material.document_date else '日期未识别'}",
                    "present": True,
                    "pages": pages,
                }
            )
        materials.append(
            {
                "id": "archive",
                "label": "既有档案",
                "meta": f"版本 {extraction['fields'].get('archive_version', {}).get('value', '未知')}",
                "present": True,
                "pages": 1,
            }
        )
        comparisons = {
            row["mode"]: {
                "cost": row["cost_cny"],
                "runtime": row["runtime_seconds"],
                "calls": row["llm_calls"],
                "triggered": row["routing_triggered"],
            }
            for row in summary["runs"]
            if row["case_id"] == run["case_id"]
        }
        company_name = extraction["fields"].get("company_name", {}).get("value")
        cases.append(
            {
                "caseId": run["case_id"],
                "runId": run_dir.name,
                "scenario": run["scenario"],
                "scenarioLabel": SCENARIO_LABELS.get(run["scenario"], run["scenario"]),
                "companyName": company_name or "企业名称未识别",
                "description": SCENARIO_DESCRIPTIONS.get(
                    run["scenario"],
                    manifest.description,
                ),
                "taskType": manifest.task_type,
                "report": report,
                "changes": changes,
                "materials": materials,
                "materialSummary": f"{sum(item['present'] for item in materials if item['id'] != 'archive')}/4",
                "comparison": comparisons,
                "callCount": len(calls),
                "archiveVersion": extraction["fields"].get("archive_version", {}).get("value"),
            }
        )

    payload = {
        "generatedAt": summary.get("created_at"),
        "datasetHash": (summary.get("freeze") or {}).get("dataset_sha256"),
        "model": summary.get("model"),
        "cases": cases,
    }
    serialized = json.dumps(payload, ensure_ascii=False, indent=2).replace("</", "<\\/")
    template = template_path.read_text(encoding="utf-8")
    if "__REPORT_DATA__" not in template:
        raise ValueError("template is missing __REPORT_DATA__ placeholder")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        template.replace("__REPORT_DATA__", serialized),
        encoding="utf-8",
    )
    return output_path
