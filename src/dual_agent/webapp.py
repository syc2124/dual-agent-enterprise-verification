from __future__ import annotations

import json
import hashlib
import mimetypes
import re
import shutil
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Any
from uuid import uuid4

from flask import Flask, jsonify, request, send_file
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from .case_io import read_material_text
from .config import Settings
from .models import DOCUMENT_LABELS, FIELD_LABELS, FIELD_ORDER
from .workbench import (
    VERIFICATION_MODES,
    WorkbenchVerificationError,
    apply_field_review,
    finalize_task,
    run_task_verification,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_ROOT = PROJECT_ROOT / "data" / "workbench"
WORKBENCH_PAGE = PROJECT_ROOT / "app" / "workbench.html"
REPORT_PAGE = PROJECT_ROOT / "app" / "report.html"
EXAMPLE_CASE = PROJECT_ROOT / "examples" / "C-001"
EXAMPLE_DEMO_MATERIALS = {
    "business_license": (
        EXAMPLE_CASE
        / "demo_materials"
        / "杭州启衡精密机械有限公司_营业执照_20261121.pdf"
    ),
    "business_premises_proof": (
        EXAMPLE_CASE
        / "demo_materials"
        / "杭州启衡精密机械有限公司_经营场所证明_20261121.pdf"
    ),
    "change_application": (
        EXAMPLE_CASE
        / "demo_materials"
        / "企业客户资料变更申请书_杭州启衡_20261121.pdf"
    ),
    "authorization_letter": (
        EXAMPLE_CASE
        / "demo_materials"
        / "法定代表人授权委托书_杭州启衡_20261121.pdf"
    ),
}
EXAMPLE_DEMO_ARCHIVE = (
    EXAMPLE_CASE
    / "demo_materials"
    / "存量客户档案_杭州启衡_v7.pdf"
)
DEMO_VARIANTS = {
    "normal": {
        "label": "正常流程",
    },
    "address_conflict": {
        "label": "地址材料冲突",
        "document_type": "change_application",
        "path": (
            EXAMPLE_CASE
            / "test_variants"
            / "企业客户资料变更申请书_地址冲突测试.pdf"
        ),
    },
    "expired_premises": {
        "label": "经营场所证明过期",
        "document_type": "business_premises_proof",
        "path": (
            EXAMPLE_CASE
            / "test_variants"
            / "经营场所证明_已过期测试.pdf"
        ),
    },
    "quarterly_revenue": {
        "label": "季度收入证据不足",
        "document_type": "change_application",
        "path": (
            EXAMPLE_CASE
            / "test_variants"
            / "企业客户资料变更申请书_季度收入测试.pdf"
        ),
    },
    "missing_authorization": {
        "label": "缺少授权委托书",
    },
}

SCENARIOS = {
    "new_record": "首次建档",
    "information_update": "资料变更",
}
REQUIRED_DOCUMENTS = tuple(str(key) for key in DOCUMENT_LABELS)
ALLOWED_UPLOAD_EXTENSIONS = {".txt", ".md", ".pdf", ".png", ".jpg", ".jpeg"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def utc_now() -> str:
    return datetime.now().astimezone().isoformat()


def task_stage(task: dict) -> tuple[str, str]:
    status = task.get("status", "draft")
    if status in {"draft"}:
        return "intake", "资料受理"
    if status in {"ready_for_verification", "verifying"}:
        return "verify", "智能核验"
    if status == "verification_completed":
        return "review", "人工复核"
    return "confirm", "确认回写"


def task_summary(task: dict) -> dict:
    stage, stage_label = task_stage(task)
    materials = task.get("materials", {})
    material_count = sum(
        1 for document_type in REQUIRED_DOCUMENTS if materials.get(document_type)
    )
    verification = task.get("verification") or {}
    report = verification.get("report") or {}
    reviews = verification.get("field_reviews") or {}
    items = [
        item for item in report.get("items", []) if item.get("scope_authorized")
    ]
    counts = {
        "submitable": 0,
        "needs_confirmation": 0,
        "needs_evidence": 0,
        "prohibited": 0,
    }
    for item in items:
        status = reviews.get(item["field"], {}).get("status", item["status"])
        counts[status] += 1
    final_confirmation = task.get("final_confirmation") or {}
    final_audit = final_confirmation.get("audit") or {}
    archive_version = (
        final_audit.get("committed_version")
        or (task.get("archive") or {}).get("archive_version")
        or next(
            (
                item.get("suggested_value")
                for item in items
                if item.get("field") == "archive_version"
            ),
            "new",
        )
    )
    status_labels = {
        "draft": "草稿",
        "ready_for_verification": "待核验",
        "verifying": "核验中",
        "verification_completed": "待复核",
        "finalizing": "回写中",
        "simulation_completed": "已完成",
    }
    return {
        "task_id": task["task_id"],
        "customer_name": task["customer_name"],
        "scenario": task["scenario"],
        "scenario_label": task["scenario_label"],
        "business_type": task["business_type"],
        "status": task.get("status", "draft"),
        "status_label": status_labels.get(task.get("status"), task.get("status")),
        "stage": stage,
        "stage_label": stage_label,
        "material_count": material_count,
        "required_material_count": len(REQUIRED_DOCUMENTS),
        "materials_complete": material_count == len(REQUIRED_DOCUMENTS),
        "archive_required": task["scenario"] == "information_update",
        "archive_present": task.get("archive") is not None,
        "archive_version": archive_version,
        "has_verification": bool(report),
        "reviewed_count": len(reviews),
        "risk_counts": counts,
        "risk_count": sum(
            counts[status]
            for status in ("needs_confirmation", "needs_evidence", "prohibited")
        ),
        "verification_mode": task.get("verification_mode", "offline"),
        "created_at": task["created_at"],
        "updated_at": task["updated_at"],
        "last_event": (task.get("audit") or [{}])[-1].get("detail", ""),
    }


def parse_archive_pdf(path: Path) -> dict:
    text = read_material_text(path)
    values: dict[str, Any] = {}
    label_to_field = {label: field for field, label in FIELD_LABELS.items()}
    for line in text.splitlines():
        match = re.match(r"^\s*([^：:]+)[：:]\s*(.+?)\s*$", line)
        if not match:
            continue
        label, value = match.groups()
        field = label_to_field.get(label.strip())
        if field:
            values[field] = value.strip()
    if not values:
        raise ValueError("PDF 中未识别到可用的企业档案字段")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
    version = str(values.get("archive_version") or f"pdf-{digest}")
    values["archive_version"] = version
    return {
        "archive_version": version,
        "source_format": "pdf",
        "values": values,
    }


def create_app(data_root: Path | None = None) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
    root = (data_root or DEFAULT_DATA_ROOT).resolve()
    root.mkdir(parents=True, exist_ok=True)
    lock = Lock()

    def task_dir(task_id: str) -> Path:
        return root / task_id

    def task_file(task_id: str) -> Path:
        return task_dir(task_id) / "task.json"

    def load_task(task_id: str) -> dict:
        path = task_file(task_id)
        if not path.is_file():
            raise FileNotFoundError(task_id)
        return json.loads(path.read_text(encoding="utf-8"))

    def save_task(task: dict) -> dict:
        task["updated_at"] = utc_now()
        task["readiness"] = readiness(task)
        task_file(task["task_id"]).write_text(
            json.dumps(task, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return task

    def readiness(task: dict) -> dict:
        present_types = {
            document_type
            for document_type, material in task.get("materials", {}).items()
            if material
        }
        missing_materials = [
            document_type
            for document_type in REQUIRED_DOCUMENTS
            if document_type not in present_types
        ]
        archive_required = task["scenario"] == "information_update"
        archive_present = task.get("archive") is not None
        ready = not missing_materials and (archive_present or not archive_required)
        return {
            "ready": ready,
            "missing_materials": missing_materials,
            "archive_required": archive_required,
            "archive_present": archive_present,
        }

    def new_task(payload: dict) -> dict:
        scenario = str(payload.get("scenario", "")).strip()
        if scenario not in SCENARIOS:
            raise ValueError("请选择有效的业务场景")
        customer_name = str(payload.get("customer_name", "")).strip()
        if not customer_name:
            raise ValueError("请填写客户名称")
        business_type = str(payload.get("business_type", "")).strip() or SCENARIOS[scenario]
        description = str(payload.get("description", "")).strip()
        requested_fields = payload.get("authorized_fields") or (
            list(FIELD_ORDER) if scenario == "new_record" else ["business_address"]
        )
        authorized_fields = [field for field in requested_fields if field in FIELD_ORDER]
        if not authorized_fields:
            raise ValueError("至少选择一个允许处理的字段")
        verification_mode = str(payload.get("verification_mode", "offline")).strip()
        if verification_mode not in VERIFICATION_MODES:
            raise ValueError("请选择有效的核验模式")
        now = datetime.now().astimezone()
        task_id = f"TASK-{now:%Y%m%d-%H%M%S}-{uuid4().hex[:6].upper()}"
        directory = task_dir(task_id)
        directory.mkdir(parents=True, exist_ok=False)
        task = {
            "task_id": task_id,
            "scenario": scenario,
            "scenario_label": SCENARIOS[scenario],
            "customer_name": customer_name,
            "business_type": business_type,
            "description": description,
            "authorized_fields": authorized_fields,
            "verification_mode": verification_mode,
            "status": "draft",
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "materials": {},
            "archive": None,
            "audit": [
                {
                    "event": "task_created",
                    "at": utc_now(),
                    "detail": f"创建{SCENARIOS[scenario]}任务",
                }
            ],
        }
        return save_task(task)

    @app.get("/")
    def index():
        return send_file(WORKBENCH_PAGE)

    @app.get("/report.html")
    def report_preview():
        return send_file(REPORT_PAGE)

    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "ok": True,
                "service": "customer-data-workbench",
                "model_configured": bool(Settings.from_env().api_key),
            }
        )

    @app.post("/api/tasks")
    def create_task():
        payload = request.get_json(silent=True) or {}
        try:
            with lock:
                task = new_task(payload)
            return jsonify(task), 201
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/tasks/<task_id>")
    def get_task(task_id: str):
        try:
            return jsonify(load_task(task_id))
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404

    @app.delete("/api/tasks/<task_id>")
    def delete_task(task_id: str):
        try:
            with lock:
                task = load_task(task_id)
                if task.get("status") in {"verifying", "finalizing"}:
                    return jsonify({"error": "任务正在执行，暂时不能删除"}), 409
                target = task_dir(task_id).resolve()
                if target.parent != root or target.name != task["task_id"]:
                    return jsonify({"error": "任务路径无效"}), 400
                shutil.rmtree(target)
            return "", 204
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404

    @app.get("/api/tasks")
    def list_tasks():
        summaries = []
        for directory in root.iterdir():
            if not directory.is_dir():
                continue
            path = directory / "task.json"
            if not path.is_file():
                continue
            try:
                summaries.append(task_summary(load_task(directory.name)))
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
        summaries.sort(key=lambda item: item["updated_at"], reverse=True)
        return jsonify({"tasks": summaries, "total": len(summaries)})

    @app.patch("/api/tasks/<task_id>/context")
    def update_task_context(task_id: str):
        payload = request.get_json(silent=True) or {}
        try:
            with lock:
                task = load_task(task_id)
                if task["status"] not in {"draft", "ready_for_verification"}:
                    return jsonify({"error": "核验开始后不能修改任务信息"}), 409

                customer_name = str(
                    payload.get("customer_name", task["customer_name"])
                ).strip()
                business_type = str(
                    payload.get("business_type", task["business_type"])
                ).strip()
                description = str(
                    payload.get("description", task.get("description", ""))
                ).strip()
                requested_fields = payload.get(
                    "authorized_fields",
                    task.get("authorized_fields", []),
                )
                if not customer_name:
                    return jsonify({"error": "客户名称不能为空"}), 400
                if not business_type:
                    return jsonify({"error": "业务类型不能为空"}), 400
                if not isinstance(requested_fields, list):
                    return jsonify({"error": "处理字段格式无效"}), 400
                authorized_fields = [
                    field for field in requested_fields if field in FIELD_ORDER
                ]
                if not authorized_fields:
                    return jsonify({"error": "至少选择一个允许处理的字段"}), 400

                changed = [
                    key
                    for key, old, new in (
                        ("customer_name", task["customer_name"], customer_name),
                        ("business_type", task["business_type"], business_type),
                        ("description", task.get("description", ""), description),
                        (
                            "authorized_fields",
                            task.get("authorized_fields", []),
                            authorized_fields,
                        ),
                    )
                    if old != new
                ]
                task["customer_name"] = customer_name
                task["business_type"] = business_type
                task["description"] = description
                task["authorized_fields"] = authorized_fields
                task["status"] = "draft"
                if changed:
                    task["audit"].append(
                        {
                            "event": "task_context_updated",
                            "at": utc_now(),
                            "detail": "更新任务信息：" + "、".join(changed),
                        }
                    )
                save_task(task)
            return jsonify(task)
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404

    @app.post("/api/tasks/<task_id>/materials/<document_type>")
    def upload_material(task_id: str, document_type: str):
        if document_type not in REQUIRED_DOCUMENTS:
            return jsonify({"error": "无效的材料类型"}), 400
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            return jsonify({"error": "请选择要上传的材料"}), 400
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in ALLOWED_UPLOAD_EXTENSIONS:
            return jsonify({"error": "暂不支持该文件格式"}), 400
        try:
            with lock:
                task = load_task(task_id)
                if task["status"] in {"verifying", "finalizing", "simulation_completed"}:
                    return jsonify({"error": "当前任务状态不允许替换材料"}), 409
                target_dir = task_dir(task_id) / "materials"
                target_dir.mkdir(parents=True, exist_ok=True)
                safe_stem = secure_filename(Path(upload.filename).stem) or "upload"
                stored_name = f"{document_type}-{safe_stem}{suffix}"
                target = target_dir / stored_name
                upload.save(target)
                task["materials"][document_type] = {
                    "document_type": document_type,
                    "label": DOCUMENT_LABELS[document_type],
                    "original_name": upload.filename,
                    "stored_path": str(target.relative_to(task_dir(task_id))).replace("\\", "/"),
                    "size_bytes": target.stat().st_size,
                    "uploaded_at": utc_now(),
                }
                if task.pop("verification", None):
                    task["audit"].append(
                        {
                            "event": "verification_invalidated",
                            "at": utc_now(),
                            "detail": "材料已替换，原核验结果失效",
                        }
                    )
                task["status"] = "draft"
                task["audit"].append(
                    {
                        "event": "material_uploaded",
                        "at": utc_now(),
                        "detail": f"上传材料：{DOCUMENT_LABELS[document_type]}",
                    }
                )
                save_task(task)
            return jsonify(task)
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404

    @app.post("/api/tasks/<task_id>/materials/<document_type>/example")
    def use_example_material(task_id: str, document_type: str):
        if document_type not in REQUIRED_DOCUMENTS:
            return jsonify({"error": "无效的材料类型"}), 400
        payload = request.get_json(silent=True) or {}
        variant = str(payload.get("variant", "")).strip()
        if variant not in DEMO_VARIANTS:
            return jsonify({"error": "无效的场景示例"}), 400
        variant_config = DEMO_VARIANTS[variant]
        expected_type = variant_config.get("document_type")
        if expected_type and expected_type != document_type:
            return jsonify({"error": "场景示例与材料类型不匹配"}), 400
        if variant == "missing_authorization" and document_type != "authorization_letter":
            return jsonify({"error": "缺少授权示例只能用于授权委托书"}), 400

        try:
            with lock:
                task = load_task(task_id)
                if task["status"] in {"verifying", "finalizing", "simulation_completed"}:
                    return jsonify({"error": "当前任务状态不允许切换示例材料"}), 409
                target_dir = task_dir(task_id) / "materials"
                target_dir.mkdir(parents=True, exist_ok=True)
                if variant == "missing_authorization":
                    task["materials"].pop(document_type, None)
                    detail = "载入场景示例：移除授权委托书"
                else:
                    source = (
                        EXAMPLE_DEMO_MATERIALS[document_type]
                        if variant == "normal"
                        else variant_config["path"]
                    )
                    if not source.is_file():
                        return jsonify({"error": "场景示例文件不存在"}), 404
                    target = target_dir / f"example-{variant}{source.suffix.lower()}"
                    shutil.copyfile(source, target)
                    task["materials"][document_type] = {
                        "document_type": document_type,
                        "label": DOCUMENT_LABELS[document_type],
                        "original_name": source.name,
                        "stored_path": str(
                            target.relative_to(task_dir(task_id))
                        ).replace("\\", "/"),
                        "size_bytes": target.stat().st_size,
                        "uploaded_at": utc_now(),
                    }
                    if variant == "quarterly_revenue":
                        requested = set(task.get("authorized_fields", []))
                        requested.update(
                            {"business_address", "revenue", "statistical_period"}
                        )
                        task["authorized_fields"] = [
                            field for field in FIELD_ORDER if field in requested
                        ]
                    detail = f"载入场景示例：{variant_config['label']}"
                if task.pop("verification", None):
                    task["audit"].append(
                        {
                            "event": "verification_invalidated",
                            "at": utc_now(),
                            "detail": "示例材料已切换，原核验结果失效",
                        }
                    )
                task["status"] = "draft"
                task["audit"].append(
                    {"event": "example_material_loaded", "at": utc_now(), "detail": detail}
                )
                save_task(task)
            return jsonify(task)
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404
        except OSError as exc:
            return jsonify({"error": f"场景示例加载失败：{exc}"}), 400

    def material_path(task: dict, document_type: str) -> Path:
        material = task.get("materials", {}).get(document_type)
        if not material:
            raise FileNotFoundError(document_type)
        path = (task_dir(task["task_id"]) / material["stored_path"]).resolve()
        if task_dir(task["task_id"]).resolve() not in path.parents:
            raise ValueError("材料路径超出任务目录")
        return path

    @app.get("/api/tasks/<task_id>/materials/<document_type>/preview")
    def preview_material(task_id: str, document_type: str):
        if document_type not in REQUIRED_DOCUMENTS:
            return jsonify({"error": "无效的材料类型"}), 400
        try:
            task = load_task(task_id)
            material = task["materials"][document_type]
            path = material_path(task, document_type)
            return jsonify(
                {
                    "document_type": document_type,
                    "label": material["label"],
                    "original_name": material["original_name"],
                    "preview_kind": path.suffix.lower().lstrip("."),
                    "text": read_material_text(path),
                    "file_url": (
                        f"/api/tasks/{task_id}/materials/{document_type}/file"
                    ),
                }
            )
        except FileNotFoundError:
            return jsonify({"error": "任务或材料不存在"}), 404
        except (OSError, ValueError) as exc:
            return jsonify({"error": f"材料无法预览：{exc}"}), 422

    @app.get("/api/tasks/<task_id>/materials/<document_type>/file")
    def material_file(task_id: str, document_type: str):
        if document_type not in REQUIRED_DOCUMENTS:
            return jsonify({"error": "无效的材料类型"}), 400
        try:
            task = load_task(task_id)
            material = task["materials"][document_type]
            path = material_path(task, document_type)
            mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            return send_file(
                path,
                mimetype=mime_type,
                as_attachment=False,
                download_name=material["original_name"],
            )
        except FileNotFoundError:
            return jsonify({"error": "任务或材料不存在"}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    def archive_path(task: dict) -> Path:
        archive = task.get("archive")
        if not archive:
            raise FileNotFoundError("archive")
        path = (task_dir(task["task_id"]) / archive["stored_path"]).resolve()
        if task_dir(task["task_id"]).resolve() not in path.parents:
            raise ValueError("档案路径超出任务目录")
        return path

    @app.get("/api/tasks/<task_id>/archive/preview")
    def preview_archive(task_id: str):
        try:
            task = load_task(task_id)
            archive = task["archive"]
            path = archive_path(task)
            text = (
                path.read_text(encoding="utf-8")
                if path.suffix.lower() == ".json"
                else read_material_text(path)
            )
            return jsonify(
                {
                    "original_name": archive["original_name"],
                    "preview_kind": path.suffix.lower().lstrip("."),
                    "text": text,
                    "file_url": f"/api/tasks/{task_id}/archive/file",
                }
            )
        except FileNotFoundError:
            return jsonify({"error": "任务或既有档案不存在"}), 404
        except (OSError, ValueError) as exc:
            return jsonify({"error": f"既有档案无法预览：{exc}"}), 422

    @app.get("/api/tasks/<task_id>/archive/file")
    def archive_file(task_id: str):
        try:
            task = load_task(task_id)
            archive = task["archive"]
            path = archive_path(task)
            mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            return send_file(
                path,
                mimetype=mime_type,
                as_attachment=False,
                download_name=archive["original_name"],
            )
        except FileNotFoundError:
            return jsonify({"error": "任务或既有档案不存在"}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/tasks/<task_id>/archive")
    def upload_archive(task_id: str):
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            return jsonify({"error": "请选择既有档案 JSON 或 PDF"}), 400
        suffix = Path(upload.filename).suffix.lower()
        if suffix not in {".json", ".pdf"}:
            return jsonify({"error": "既有档案必须是 JSON 或 PDF 文件"}), 400
        content_bytes = upload.read()
        try:
            if suffix == ".json":
                archive_data = json.loads(content_bytes.decode("utf-8"))
                if (
                    not isinstance(archive_data, dict)
                    or not isinstance(archive_data.get("values"), dict)
                ):
                    raise ValueError("档案 JSON 必须包含 values 对象")
                parsed_field_count = len(archive_data["values"])
            else:
                raw_target = task_dir(task_id) / "archive.pdf"
                raw_target.write_bytes(content_bytes)
                archive_data = parse_archive_pdf(raw_target)
                parsed_field_count = len(archive_data["values"])
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, OSError) as exc:
            return jsonify({"error": f"档案格式无效：{exc}"}), 400
        try:
            with lock:
                task = load_task(task_id)
                if task["status"] in {"verifying", "finalizing", "simulation_completed"}:
                    return jsonify({"error": "当前任务状态不允许替换既有档案"}), 409
                target = task_dir(task_id) / "archive.json"
                target.write_text(
                    json.dumps(archive_data, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                stored_path = "archive.pdf" if suffix == ".pdf" else "archive.json"
                task["archive"] = {
                    "original_name": upload.filename,
                    "stored_path": stored_path,
                    "size_bytes": len(content_bytes),
                    "archive_version": archive_data.get("archive_version", "unknown"),
                    "source_format": suffix.lstrip("."),
                    "parsed_field_count": parsed_field_count,
                    "uploaded_at": utc_now(),
                }
                if task.pop("verification", None):
                    task["audit"].append(
                        {
                            "event": "verification_invalidated",
                            "at": utc_now(),
                            "detail": "既有档案已替换，原核验结果失效",
                        }
                    )
                task["status"] = "draft"
                task["audit"].append(
                    {
                        "event": "archive_uploaded",
                        "at": utc_now(),
                        "detail": f"上传既有客户档案：{suffix.lstrip('.').upper()}",
                    }
                )
                save_task(task)
            return jsonify(task)
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404

    @app.post("/api/tasks/<task_id>/start")
    def start_task(task_id: str):
        try:
            with lock:
                task = load_task(task_id)
                result = readiness(task)
                if not result["ready"]:
                    return jsonify({"error": "材料尚未齐全", "readiness": result}), 409
                task["status"] = "ready_for_verification"
                task["audit"].append(
                    {
                        "event": "ready_for_verification",
                        "at": utc_now(),
                        "detail": "材料检查通过，等待第二阶段核验执行",
                    }
                )
                save_task(task)
            return jsonify(task)
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404

    @app.post("/api/tasks/<task_id>/verify")
    def verify_task(task_id: str):
        payload = request.get_json(silent=True) or {}
        try:
            with lock:
                task = load_task(task_id)
                if task["status"] in {"verification_completed", "simulation_completed"}:
                    return jsonify(task)
                if task["status"] == "verifying":
                    return jsonify({"error": "任务正在核验"}), 409
                result = readiness(task)
                if not result["ready"] or task["status"] != "ready_for_verification":
                    return jsonify(
                        {
                            "error": "请先完成材料检查并进入待核验队列",
                            "readiness": result,
                        }
                    ), 409
                mode = str(
                    payload.get("mode") or task.get("verification_mode") or "offline"
                )
                if mode not in VERIFICATION_MODES:
                    return jsonify({"error": "不支持的核验模式"}), 400
                task["verification_mode"] = mode
                task["status"] = "verifying"
                task["audit"].append(
                    {
                        "event": "verification_started",
                        "at": utc_now(),
                        "detail": f"开始核验：{VERIFICATION_MODES[mode]}",
                    }
                )
                save_task(task)

            try:
                verification = run_task_verification(
                    task_dir(task_id),
                    task,
                    mode=mode,
                )
            except WorkbenchVerificationError as exc:
                with lock:
                    failed_task = load_task(task_id)
                    failed_task["status"] = "ready_for_verification"
                    failed_task["audit"].append(
                        {
                            "event": "verification_failed",
                            "at": utc_now(),
                            "detail": f"核验失败：{str(exc)[:240]}",
                        }
                    )
                    save_task(failed_task)
                return jsonify({"error": str(exc)}), 422

            with lock:
                completed_task = load_task(task_id)
                completed_task["verification"] = verification
                completed_task["status"] = "verification_completed"
                completed_task["audit"].append(
                    {
                        "event": "verification_completed",
                        "at": utc_now(),
                        "detail": (
                            f"核验完成：{verification['mode_label']}，"
                            f"{verification['report']['summary']['total']} 个字段"
                        ),
                    }
                )
                save_task(completed_task)
            return jsonify(completed_task)
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404

    @app.patch("/api/tasks/<task_id>/fields/<field>")
    def review_field(task_id: str, field: str):
        payload = request.get_json(silent=True) or {}
        try:
            with lock:
                task = load_task(task_id)
                apply_field_review(task, field, payload)
                decision = str(payload.get("decision", ""))
                task["audit"].append(
                    {
                        "event": "field_reviewed",
                        "at": utc_now(),
                        "detail": f"{FIELD_LABELS.get(field, field)}：{decision}",
                    }
                )
                save_task(task)
            return jsonify(task)
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404
        except WorkbenchVerificationError as exc:
            return jsonify({"error": str(exc)}), 422

    @app.post("/api/tasks/<task_id>/finalize")
    def finalize(task_id: str):
        payload = request.get_json(silent=True) or {}
        fields = payload.get("fields")
        if not isinstance(fields, list):
            return jsonify({"error": "请选择最终确认字段"}), 400
        try:
            with lock:
                task = load_task(task_id)
                if task["status"] == "simulation_completed":
                    return jsonify(task)
                if task["status"] == "finalizing":
                    return jsonify({"error": "任务正在执行最终确认"}), 409
                if task["status"] != "verification_completed":
                    return jsonify({"error": "请先完成字段核验与客户经理复核"}), 409
                task["status"] = "finalizing"
                task["audit"].append(
                    {
                        "event": "final_confirmation_started",
                        "at": utc_now(),
                        "detail": "开始检查最终变更集并执行模拟写回",
                    }
                )
                save_task(task)

            try:
                finalized = finalize_task(
                    task_dir(task_id),
                    task,
                    fields=fields,
                    confirmed_by=str(payload.get("confirmed_by", "")),
                    note=str(payload.get("note", "")),
                )
            except WorkbenchVerificationError as exc:
                with lock:
                    failed_task = load_task(task_id)
                    failed_task["status"] = "verification_completed"
                    failed_task["audit"].append(
                        {
                            "event": "final_confirmation_failed",
                            "at": utc_now(),
                            "detail": f"最终确认失败：{str(exc)[:240]}",
                        }
                    )
                    save_task(failed_task)
                return jsonify({"error": str(exc)}), 422

            with lock:
                finalized["audit"].append(
                    {
                        "event": "final_confirmation_completed",
                        "at": utc_now(),
                        "detail": (
                            f"模拟写回完成：{len(finalized['final_confirmation']['fields'])} "
                            "个字段，回读一致"
                        ),
                    }
                )
                save_task(finalized)
            return jsonify(finalized)
        except FileNotFoundError:
            return jsonify({"error": "任务不存在"}), 404

    @app.post("/api/demo-task")
    def demo_task():
        payload = request.get_json(silent=True) or {}
        scenario = str(payload.get("scenario", "information_update"))
        variant = str(payload.get("variant", "normal"))
        if variant not in DEMO_VARIANTS:
            return jsonify({"error": "不支持的演示情形"}), 400
        try:
            with lock:
                authorized_fields = (
                    ["business_address"]
                    if scenario == "information_update"
                    else list(FIELD_ORDER)
                )
                if scenario == "information_update" and variant == "quarterly_revenue":
                    authorized_fields = [
                        "business_address",
                        "revenue",
                        "statistical_period",
                    ]
                task = new_task(
                    {
                        "scenario": scenario,
                        "customer_name": "杭州启衡精密机械有限公司",
                        "business_type": "经营地址变更" if scenario == "information_update" else "新客户建档",
                        "description": f"演示任务：{DEMO_VARIANTS[variant]['label']}",
                        "authorized_fields": authorized_fields,
                        "verification_mode": "offline",
                    }
                )
                source_case = EXAMPLE_CASE
                manifest = json.loads((source_case / "case.json").read_text(encoding="utf-8"))
                target_materials = task_dir(task["task_id"]) / "materials"
                target_materials.mkdir(parents=True, exist_ok=True)
                for material in manifest["materials"]:
                    demo_source = EXAMPLE_DEMO_MATERIALS[material["document_type"]]
                    source = (
                        demo_source
                        if demo_source.is_file()
                        else source_case / material["path"]
                    )
                    target = target_materials / (
                        f"{material['document_type']}{source.suffix.lower()}"
                    )
                    shutil.copyfile(source, target)
                    task["materials"][material["document_type"]] = {
                        "document_type": material["document_type"],
                        "label": DOCUMENT_LABELS[material["document_type"]],
                        "original_name": source.name,
                        "stored_path": str(target.relative_to(task_dir(task["task_id"]))).replace("\\", "/"),
                        "size_bytes": target.stat().st_size,
                        "uploaded_at": utc_now(),
                    }
                if variant == "missing_authorization":
                    task["materials"].pop("authorization_letter", None)
                elif variant != "normal":
                    variant_config = DEMO_VARIANTS[variant]
                    document_type = variant_config["document_type"]
                    variant_source = variant_config["path"]
                    if not variant_source.is_file():
                        raise ValueError("演示变体文件不存在")
                    target = target_materials / f"{document_type}.pdf"
                    shutil.copyfile(variant_source, target)
                    task["materials"][document_type] = {
                        "document_type": document_type,
                        "label": DOCUMENT_LABELS[document_type],
                        "original_name": variant_source.name,
                        "stored_path": str(
                            target.relative_to(task_dir(task["task_id"]))
                        ).replace("\\", "/"),
                        "size_bytes": target.stat().st_size,
                        "uploaded_at": utc_now(),
                    }
                if scenario == "information_update":
                    source_archive = EXAMPLE_DEMO_ARCHIVE
                    if not source_archive.is_file():
                        source_archive = source_case / manifest["archive_path"]
                    target_archive = task_dir(task["task_id"]) / (
                        f"archive{source_archive.suffix.lower()}"
                    )
                    shutil.copyfile(source_archive, target_archive)
                    archive_data = (
                        parse_archive_pdf(target_archive)
                        if target_archive.suffix.lower() == ".pdf"
                        else json.loads(target_archive.read_text(encoding="utf-8"))
                    )
                    (task_dir(task["task_id"]) / "archive.json").write_text(
                        json.dumps(archive_data, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    task["archive"] = {
                        "original_name": source_archive.name,
                        "stored_path": target_archive.name,
                        "size_bytes": target_archive.stat().st_size,
                        "archive_version": archive_data.get("archive_version", "unknown"),
                        "source_format": target_archive.suffix.lower().lstrip("."),
                        "parsed_field_count": len(archive_data.get("values", {})),
                        "uploaded_at": utc_now(),
                    }
                task["audit"].append(
                    {
                        "event": "demo_loaded",
                        "at": utc_now(),
                        "detail": f"载入演示材料：{DEMO_VARIANTS[variant]['label']}",
                    }
                )
                save_task(task)
            return jsonify(task), 201
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.errorhandler(RequestEntityTooLarge)
    def file_too_large(_error):
        return jsonify({"error": "单个文件不能超过20 MB"}), 413

    return app


def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    app = create_app()
    app.run(host=host, port=port, debug=False, threaded=True)
