from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .case_io import read_material_text
from .config import Settings
from .pipeline import run_case
from .simulation import (
    SimulationError,
    build_confirmation_pack,
    simulate_commit,
)

VERIFICATION_MODES = {
    "offline": "本地规则演示",
    "adaptive": "风险路由（DeepSeek）",
    "dual": "双智能体（DeepSeek）",
    "single": "单模型（DeepSeek）",
}

REVIEW_DECISIONS = {
    "accept",
    "modify",
    "need_evidence",
    "reject",
    "reset",
}
FINALIZABLE_STATUSES = {"submitable", "needs_confirmation"}
SYSTEM_MANAGED_FIELDS = {"archive_version"}


class WorkbenchVerificationError(RuntimeError):
    pass


def prepare_task_case(task_root: Path, task: dict) -> Path:
    """Convert uploaded workbench materials into the canonical run_case input."""
    task_root = task_root.resolve()
    materials = []
    material_dates: list[date] = []

    for document_type, material in task.get("materials", {}).items():
        stored_path = (task_root / material["stored_path"]).resolve()
        if task_root not in stored_path.parents:
            raise WorkbenchVerificationError("材料路径超出任务目录")
        try:
            text = read_material_text(stored_path)
        except (OSError, ValueError) as exc:
            raise WorkbenchVerificationError(
                f"{material['label']}无法解析：{exc}"
            ) from exc
        document_date = _date_after_label(text, "材料日期")
        if document_date:
            material_dates.append(document_date)
        materials.append(
            {
                "document_id": document_type,
                "document_type": document_type,
                "title": material["label"],
                "path": material["stored_path"],
                "document_date": (
                    document_date.isoformat() if document_date else None
                ),
                "valid_until": _valid_until(text, document_type),
            }
        )

    if task["scenario"] == "information_update":
        archive_path = task_root / "archive.json"
        if not archive_path.is_file():
            raise WorkbenchVerificationError("资料变更任务缺少既有档案")
        archive_name = "archive.json"
    else:
        archive_path = task_root / "empty_archive.json"
        archive_path.write_text(
            json.dumps(
                {"archive_version": "new", "values": {}},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        archive_name = "empty_archive.json"

    created_at = datetime.fromisoformat(task["created_at"])
    as_of_date = max(material_dates, default=created_at.date())
    manifest = {
        "case_id": task["task_id"],
        "task_type": task["business_type"],
        "description": task.get("description") or task["scenario_label"],
        "as_of_date": as_of_date.isoformat(),
        "scenario": task["scenario"],
        "materials": materials,
        "archive_path": archive_name,
    }
    case_path = task_root / "case.json"
    case_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return case_path


def run_task_verification(
    task_root: Path,
    task: dict,
    *,
    mode: str | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    resolved_mode = mode or task.get("verification_mode") or "offline"
    if resolved_mode not in VERIFICATION_MODES:
        raise WorkbenchVerificationError("不支持的核验模式")
    resolved_settings = settings or Settings.from_env()
    if resolved_mode != "offline" and not resolved_settings.api_key:
        raise WorkbenchVerificationError(
            "后端未配置 DEEPSEEK_API_KEY，当前只能使用本地规则演示"
        )

    task_root = task_root.resolve()
    case_path = prepare_task_case(task_root, task)
    runs_root = task_root / "verification_runs"
    runs_root.mkdir(parents=True, exist_ok=True)
    try:
        report, changes, run_dir = run_case(
            case_path,
            runs_root,
            mode=resolved_mode,
            settings=resolved_settings,
        )
    except Exception as exc:
        raise WorkbenchVerificationError(str(exc)) from exc

    report_data = report.model_dump(mode="json")
    authorized_fields = set(task.get("authorized_fields", []))
    for item in report_data["items"]:
        item["scope_authorized"] = item["field"] in authorized_fields
        item["system_managed"] = item["field"] in SYSTEM_MANAGED_FIELDS

    return {
        "status": "completed",
        "mode": resolved_mode,
        "mode_label": VERIFICATION_MODES[resolved_mode],
        "run_path": str(run_dir.relative_to(task_root)).replace("\\", "/"),
        "report": report_data,
        "changes": changes.model_dump(mode="json"),
        "field_reviews": {},
    }


def apply_field_review(task: dict, field: str, payload: dict) -> dict:
    if task.get("status") in {"verifying", "finalizing", "simulation_completed"}:
        raise WorkbenchVerificationError("当前任务状态不允许继续修改字段")
    verification = task.get("verification")
    if not verification:
        raise WorkbenchVerificationError("任务尚未生成核验结果")
    if field in SYSTEM_MANAGED_FIELDS:
        raise WorkbenchVerificationError("系统维护字段不能由客户经理修改")
    item = next(
        (
            candidate
            for candidate in verification["report"]["items"]
            if candidate["field"] == field
        ),
        None,
    )
    if item is None:
        raise WorkbenchVerificationError("核验结果中不存在该字段")

    decision = str(payload.get("decision", "")).strip()
    if decision not in REVIEW_DECISIONS:
        raise WorkbenchVerificationError("请选择有效的客户经理处理方式")

    reviews = verification.setdefault("field_reviews", {})
    if decision == "reset":
        reviews.pop(field, None)
        return task

    note = str(payload.get("note", "")).strip()
    if decision in {"modify", "need_evidence", "reject"} and not note:
        raise WorkbenchVerificationError("修改、补证或拒绝写入时必须填写处理说明")

    original_value = item.get("suggested_value")
    value = payload.get("value", original_value)
    authorized = field in set(task.get("authorized_fields", []))
    automated_status = item["status"]

    if decision == "accept":
        status = automated_status
        value = original_value
    elif decision == "modify":
        if not authorized:
            raise WorkbenchVerificationError("该字段不在本次任务授权处理范围内")
        if automated_status == "prohibited":
            status = "prohibited"
        elif str(value) == str(original_value):
            status = automated_status
        elif automated_status == "needs_evidence":
            status = "needs_evidence"
        else:
            status = "needs_confirmation"
    elif decision == "need_evidence":
        status = "needs_evidence"
    else:
        status = "prohibited"

    reviews[field] = {
        "decision": decision,
        "value": value,
        "status": status,
        "automated_status": automated_status,
        "note": note,
        "modified": str(value) != str(original_value),
        "scope_authorized": authorized,
        "reviewed_at": datetime.now().astimezone().isoformat(),
    }
    return task


def finalize_task(
    task_root: Path,
    task: dict,
    *,
    fields: list[str],
    confirmed_by: str,
    note: str,
) -> dict:
    """Build a reviewed change set, simulate a local commit, and read it back."""
    verification = task.get("verification")
    if not verification:
        raise WorkbenchVerificationError("任务尚未生成核验结果")
    selected_fields = list(dict.fromkeys(str(field) for field in fields if field))
    if not selected_fields:
        raise WorkbenchVerificationError("请至少选择一个最终确认字段")
    reserved = sorted(set(selected_fields) & SYSTEM_MANAGED_FIELDS)
    if reserved:
        raise WorkbenchVerificationError(
            "系统维护字段不能进入最终变更集：" + "、".join(reserved)
        )
    confirmed_by = confirmed_by.strip()
    note = note.strip()
    if not confirmed_by:
        raise WorkbenchVerificationError("请填写最终确认人")
    if not note:
        raise WorkbenchVerificationError("请填写最终确认说明")

    task_root = task_root.resolve()
    report = json.loads(json.dumps(verification["report"], ensure_ascii=False))
    items_by_field = {item["field"]: item for item in report["items"]}
    reviews = verification.get("field_reviews", {})
    authorized_fields = set(task.get("authorized_fields", []))
    selected_records = []

    for field in selected_fields:
        item = items_by_field.get(field)
        if item is None:
            raise WorkbenchVerificationError(f"核验结果中不存在字段：{field}")
        if field not in authorized_fields:
            raise WorkbenchVerificationError(
                f"{item['label']}不在本次任务授权处理范围内"
            )
        review = reviews.get(field)
        effective_status = review["status"] if review else item["status"]
        if effective_status not in FINALIZABLE_STATUSES:
            raise WorkbenchVerificationError(
                f"{item['label']}当前状态为{_status_label(effective_status)}，不能最终确认"
            )
        value = review["value"] if review else item["suggested_value"]
        if value is None or str(value).strip() == "":
            raise WorkbenchVerificationError(f"{item['label']}没有可提交值")
        if not item.get("source"):
            raise WorkbenchVerificationError(f"{item['label']}缺少原文证据，不能最终确认")
        selected_records.append(
            {
                "field": field,
                "label": item["label"],
                "automated_status": item["status"],
                "confirmed_status": effective_status,
                "archive_value": item.get("archive_value"),
                "value": value,
                "reason": item.get("reason", ""),
                "review_note": review.get("note", "") if review else "",
                "source": item.get("source"),
            }
        )

    for record in selected_records:
        item = items_by_field[record["field"]]
        item["status"] = "submitable"
        item["suggested_value"] = record["value"]
        item["reason"] = f"{item['reason']}；客户经理已完成最终确认。"

    case_path = prepare_task_case(task_root, task)
    finalization_root = task_root / "finalization_runs"
    finalization_root.mkdir(parents=True, exist_ok=True)
    run_id = (
        datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-")
        + uuid4().hex[:8]
    )
    run_dir = finalization_root / run_id
    run_dir.mkdir(parents=False, exist_ok=False)
    (run_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    changes = []
    selected_set = set(selected_fields)
    operation_map = {
        "prohibited": "blocked",
        "needs_evidence": "supplement",
        "needs_confirmation": "review",
        "submitable": "update",
    }
    for item in report["items"]:
        if item["field"] in selected_set:
            operation = "update"
            status = "submitable"
            proposed_value = items_by_field[item["field"]]["suggested_value"]
        else:
            status = item["status"]
            proposed_value = item["suggested_value"]
            same = str(proposed_value) == str(item.get("archive_value"))
            operation = (
                "no_change"
                if status == "submitable" and same
                else operation_map[status]
            )
        changes.append(
            {
                "field": item["field"],
                "label": item["label"],
                "old_value": item.get("archive_value"),
                "proposed_value": proposed_value,
                "operation": operation,
                "status": status,
                "reason": item.get("reason", ""),
                "source": item.get("source"),
            }
        )
    (run_dir / "changes.json").write_text(
        json.dumps(
            {
                "case_id": report["case_id"],
                "generated_at": datetime.now().astimezone().isoformat(),
                "export_mode": "simulation_only",
                "direct_write_allowed": False,
                "note": "仅用于本地模拟写回，不连接或修改真实银行系统。",
                "changes": changes,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (run_dir / "run_manifest.json").write_text(
        json.dumps(
            {
                "case_file": str(case_path),
                "mode": "final-confirmation",
                "model": report["model"],
                "case_id": report["case_id"],
                "scenario": task["scenario"],
                "budget_cny": 0,
                "spent_cny": 0,
                "runtime_seconds": 0,
                "routing": report.get("routing"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    finalization_record = {
        "confirmed_by": confirmed_by,
        "confirmed_at": datetime.now().astimezone().isoformat(),
        "note": note,
        "fields": selected_records,
        "direct_write_allowed": False,
    }
    (run_dir / "finalization.json").write_text(
        json.dumps(finalization_record, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    try:
        confirmation = build_confirmation_pack(
            run_dir,
            fields=selected_fields,
            confirmed_by=confirmed_by,
        )
        confirmation_path = run_dir / "confirmation.json"
        confirmation_path.write_text(
            confirmation.model_dump_json(indent=2),
            encoding="utf-8",
        )
        audit, commit_dir = simulate_commit(
            run_dir,
            confirmation_path,
            task_root / "simulations",
        )
    except SimulationError as exc:
        raise WorkbenchVerificationError(str(exc)) from exc
    if not audit.readback_verified:
        raise WorkbenchVerificationError("保存后回读校验失败，任务未标记为写回成功")

    task["status"] = "simulation_completed"
    task["final_confirmation"] = {
        "confirmed_by": confirmed_by,
        "confirmed_at": finalization_record["confirmed_at"],
        "note": note,
        "fields": selected_records,
        "run_path": str(run_dir.relative_to(task_root)).replace("\\", "/"),
        "commit_path": str(commit_dir.relative_to(task_root)).replace("\\", "/"),
        "confirmation": confirmation.model_dump(mode="json"),
        "audit": audit.model_dump(mode="json"),
        "direct_write_allowed": False,
    }
    return task


def _date_after_label(text: str, label: str) -> date | None:
    match = re.search(rf"(?m)^\s*{re.escape(label)}[：:]\s*(\d{{4}}-\d{{2}}-\d{{2}})", text)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def _valid_until(text: str, document_type: str) -> str | None:
    if document_type != "business_premises_proof":
        return None
    parsed = _date_after_label(text, "有效期至")
    return parsed.isoformat() if parsed else None


def _status_label(status: str) -> str:
    return {
        "submitable": "可提交",
        "needs_confirmation": "需确认",
        "needs_evidence": "需补证",
        "prohibited": "禁止写入",
    }.get(status, status)
