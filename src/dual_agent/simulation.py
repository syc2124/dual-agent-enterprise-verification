from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from .case_io import load_manifest
from .models import (
    ConfirmationPack,
    ConfirmedChange,
    SimulationAudit,
    SourceReference,
)


class SimulationError(RuntimeError):
    pass


def build_confirmation_pack(
    run_dir: Path,
    *,
    fields: list[str] | None = None,
    confirmed_by: str = "Relationship Manager",
) -> ConfirmationPack:
    run_dir = run_dir.resolve()
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    changes = json.loads((run_dir / "changes.json").read_text(encoding="utf-8"))
    run_manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
    case_path = Path(run_manifest["case_file"])
    manifest = load_manifest(case_path)
    archive_path = (case_path.parent / manifest.archive_path).resolve()
    archive = json.loads(archive_path.read_text(encoding="utf-8"))
    report_by_field = {item["field"]: item for item in report["items"]}
    eligible = {
        item["field"]: item
        for item in changes["changes"]
        if item["operation"] == "update"
        and report_by_field.get(item["field"], {}).get("status") == "submitable"
    }
    selected = sorted(eligible) if fields is None else fields
    invalid = [field for field in selected if field not in eligible]
    if invalid:
        raise SimulationError(
            "fields are not eligible for controlled simulation: " + ", ".join(invalid)
        )
    if not selected:
        raise SimulationError("no eligible submitable changes were selected")

    confirmed = []
    for field in selected:
        item = eligible[field]
        source_data = item.get("source")
        confirmed.append(
            ConfirmedChange(
                field=field,
                value=item["proposed_value"],
                source=SourceReference.model_validate(source_data) if source_data else None,
            )
        )
    return ConfirmationPack(
        case_id=report["case_id"],
        run_id=run_dir.name,
        archive_version=archive["archive_version"],
        confirmed_by=confirmed_by,
        confirmed_at=datetime.now().astimezone(),
        fields=confirmed,
    )


def simulate_commit(
    run_dir: Path,
    confirmation_path: Path,
    output_root: Path,
) -> tuple[SimulationAudit, Path]:
    run_dir = run_dir.resolve()
    confirmation = ConfirmationPack.model_validate_json(
        confirmation_path.read_text(encoding="utf-8")
    )
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    changes = json.loads((run_dir / "changes.json").read_text(encoding="utf-8"))
    run_manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
    case_path = Path(run_manifest["case_file"]).resolve()
    manifest = load_manifest(case_path)
    if report["case_id"] != confirmation.case_id or manifest.case_id != confirmation.case_id:
        raise SimulationError("confirmation case does not match the source run")
    if run_dir.name != confirmation.run_id:
        raise SimulationError("confirmation run id does not match the source run")

    archive_path = (case_path.parent / manifest.archive_path).resolve()
    archive_before = json.loads(archive_path.read_text(encoding="utf-8"))
    current_version = str(archive_before.get("archive_version", ""))
    if current_version != confirmation.archive_version:
        raise SimulationError(
            f"archive version changed: expected {confirmation.archive_version}, got {current_version}"
        )

    report_by_field = {item["field"]: item for item in report["items"]}
    eligible_changes = {
        item["field"]: item
        for item in changes["changes"]
        if item["operation"] == "update"
        and report_by_field.get(item["field"], {}).get("status") == "submitable"
    }
    selected_fields: list[str] = []
    for confirmed in confirmation.fields:
        change = eligible_changes.get(confirmed.field)
        if change is None:
            raise SimulationError(
                f"field is not authorized for simulation: {confirmed.field}"
            )
        if str(change["proposed_value"]) != str(confirmed.value):
            raise SimulationError(
                f"confirmed value changed for field: {confirmed.field}"
            )
        selected_fields.append(confirmed.field)
    if len(set(selected_fields)) != len(selected_fields):
        raise SimulationError("confirmation contains duplicate fields")

    key_payload = {
        "case_id": confirmation.case_id,
        "run_id": confirmation.run_id,
        "archive_version": confirmation.archive_version,
        "fields": sorted(
            (item.field, str(item.value)) for item in confirmation.fields
        ),
    }
    idempotency_key = hashlib.sha256(
        json.dumps(key_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    output_root.mkdir(parents=True, exist_ok=True)
    ledger_path = output_root / "ledger.json"
    ledger = (
        json.loads(ledger_path.read_text(encoding="utf-8"))
        if ledger_path.exists()
        else {}
    )
    before_hash = hashlib.sha256(
        json.dumps(archive_before, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    if idempotency_key in ledger:
        old_dir = Path(ledger[idempotency_key]["commit_dir"])
        audit = SimulationAudit.model_validate_json(
            (old_dir / "audit.json").read_text(encoding="utf-8")
        )
        audit.status = "duplicate_ignored"
        return audit, old_dir

    archive_after = copy.deepcopy(archive_before)
    for field in selected_fields:
        archive_after["values"][field] = next(
            item.value for item in confirmation.fields if item.field == field
        )
    committed_version = _next_version(current_version)
    archive_after["archive_version"] = committed_version
    archive_after["values"]["archive_version"] = committed_version
    archive_after["last_simulated_commit"] = {
        "run_id": confirmation.run_id,
        "confirmed_by": confirmation.confirmed_by,
        "confirmed_at": confirmation.confirmed_at.isoformat(),
        "updated_fields": selected_fields,
        "direct_write_allowed": False,
    }

    commit_id = datetime.now().astimezone().strftime("sim-%Y%m%d-%H%M%S-") + idempotency_key[:8]
    commit_dir = output_root / commit_id
    commit_dir.mkdir(parents=True, exist_ok=False)
    (commit_dir / "confirmation.json").write_text(
        confirmation.model_dump_json(indent=2),
        encoding="utf-8",
    )
    (commit_dir / "archive_before.json").write_text(
        json.dumps(archive_before, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    archive_after_path = commit_dir / "archive_after.json"
    archive_after_path.write_text(
        json.dumps(archive_after, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    read_back = json.loads(archive_after_path.read_text(encoding="utf-8"))

    mismatches = []
    for field in selected_fields:
        expected = next(
            item.value for item in confirmation.fields if item.field == field
        )
        if read_back["values"].get(field) != expected:
            mismatches.append(field)
    for field, old_value in archive_before["values"].items():
        if field == "archive_version" or field in selected_fields:
            continue
        if read_back["values"].get(field) != old_value:
            mismatches.append(field)
    if read_back["archive_version"] != committed_version:
        mismatches.append("archive_version")

    after_hash = hashlib.sha256(
        json.dumps(read_back, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    readback_verified = not mismatches
    audit = SimulationAudit(
        status="readback_verified" if readback_verified else "readback_failed",
        commit_id=commit_id,
        idempotency_key=idempotency_key,
        case_id=confirmation.case_id,
        run_id=confirmation.run_id,
        confirmed_by=confirmation.confirmed_by,
        previous_version=current_version,
        committed_version=committed_version if readback_verified else None,
        updated_fields=selected_fields,
        skipped_fields=sorted(set(eligible_changes) - set(selected_fields)),
        before_sha256=before_hash,
        after_sha256=after_hash,
        readback_verified=readback_verified,
        note=(
            "模拟写回和回读校验通过；未连接或修改真实银行系统。"
            if readback_verified
            else "模拟回读发现字段不一致，未标记为提交成功。"
        ),
    )
    (commit_dir / "audit.json").write_text(
        audit.model_dump_json(indent=2),
        encoding="utf-8",
    )
    (commit_dir / "readback.json").write_text(
        json.dumps(
            {
                "verified": readback_verified,
                "expected_version": committed_version,
                "actual_version": read_back["archive_version"],
                "updated_fields": selected_fields,
                "mismatches": mismatches,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    if readback_verified:
        ledger[idempotency_key] = {
            "commit_dir": str(commit_dir),
            "case_id": confirmation.case_id,
            "committed_at": datetime.now().astimezone().isoformat(),
        }
        ledger_path.write_text(
            json.dumps(ledger, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return audit, commit_dir


def _next_version(version: str) -> str:
    match = re.fullmatch(r"v(\d+)", version)
    if not match:
        return "v1"
    return f"v{int(match.group(1)) + 1}"
