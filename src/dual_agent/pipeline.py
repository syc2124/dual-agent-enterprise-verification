from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from .agents import (
    ExtractionAgent,
    HeuristicExtractor,
    RuleOnlyVerifier,
    VerificationAgent,
    _default_action,
)
from .case_io import load_archive, load_manifest, load_material_texts
from .config import Settings
from .domain import normalized_value
from .llm import CostTracker, DeepSeekClient
from .models import (
    CaseReport,
    ChangeEntry,
    ChangeSet,
    ExtractedField,
    FIELD_LABELS,
    FIELD_ORDER,
    ModelVerificationItem,
    RuleFinding,
    RoutingDecision,
    RoutingReason,
    STATUS_LABELS,
    VerificationItem,
    VerificationStatus,
    VerificationSummary,
)
from .reporting import render_markdown_report
from .routing import route_case
from .rules import (
    deduplicate_findings,
    deterministic_status,
    evaluate_rules,
    findings_by_field,
    scan_document_conflicts,
)

STATUS_RANK = {
    VerificationStatus.SUBMITABLE: 0,
    VerificationStatus.NEEDS_EVIDENCE: 1,
    VerificationStatus.NEEDS_CONFIRMATION: 2,
    VerificationStatus.PROHIBITED: 3,
}


def inspect_case(case_path: Path) -> tuple[object, dict, dict[str, str]]:
    case_path = case_path.resolve()
    manifest = load_manifest(case_path)
    archive = load_archive(case_path, manifest)
    material_texts = load_material_texts(case_path, manifest)
    return manifest, archive, material_texts


def run_case(
    case_path: Path,
    output_root: Path,
    *,
    mode: str,
    settings: Settings | None = None,
) -> tuple[CaseReport, ChangeSet, Path]:
    requested_mode = mode
    if requested_mode == "live":
        requested_mode = "dual"
    if requested_mode not in {"dual", "single", "adaptive", "offline"}:
        raise ValueError("mode must be dual, single, offline, or the legacy alias live")
    case_path = case_path.resolve()
    manifest = load_manifest(case_path)
    archive = load_archive(case_path, manifest)
    material_texts = load_material_texts(case_path, manifest)
    tracker = CostTracker(settings or Settings.from_env())
    started = time.perf_counter()

    routing: RoutingDecision
    if requested_mode == "dual":
        client = DeepSeekClient(tracker.settings, tracker)
        extraction = ExtractionAgent(client).extract(manifest, material_texts)
        apply_archive_context(extraction, archive)
        findings = _all_findings(extraction, manifest, archive, material_texts)
        model_items = VerificationAgent(client).verify(
            manifest,
            extraction,
            archive,
            findings,
            material_texts,
        )
        findings = deduplicate_findings(
            findings + verification_source_findings(model_items)
        )
        routing = RoutingDecision(
            policy_version="always-on",
            triggered=True,
            risk_level="forced",
            reasons=[RoutingReason(code="ALWAYS_ON_DUAL", message="当前模式强制使用核查智能体")],
            verification_agent_used=True,
            note="双智能体对照组，每个案例都调用核查智能体。",
        )
    elif requested_mode == "single":
        client = DeepSeekClient(tracker.settings, tracker)
        extraction = ExtractionAgent(client).extract(manifest, material_texts)
        apply_archive_context(extraction, archive)
        findings = _all_findings(extraction, manifest, archive, material_texts)
        model_items = RuleOnlyVerifier().verify(extraction, findings)
        routing = RoutingDecision(
            policy_version="single",
            triggered=False,
            risk_level="not_routed",
            verification_agent_used=False,
            note="单模型对照组，不启用风险路由。",
        )
    elif requested_mode == "adaptive":
        client = DeepSeekClient(tracker.settings, tracker)
        extraction = ExtractionAgent(client).extract(manifest, material_texts)
        apply_archive_context(extraction, archive)
        findings = _all_findings(extraction, manifest, archive, material_texts)
        routing = route_case(extraction, findings)
        if routing.triggered:
            model_items = VerificationAgent(client).verify(
                manifest,
                extraction,
                archive,
                findings,
                material_texts,
            )
            findings = deduplicate_findings(
                findings + verification_source_findings(model_items)
            )
        else:
            model_items = RuleOnlyVerifier().verify(extraction, findings)
    else:
        extraction = HeuristicExtractor().extract(manifest, material_texts, archive)
        apply_archive_context(extraction, archive)
        findings = _all_findings(extraction, manifest, archive, material_texts)
        model_items = RuleOnlyVerifier().verify(extraction, findings)
        routing = RoutingDecision(
            policy_version="offline",
            triggered=False,
            risk_level="not_routed",
            verification_agent_used=False,
            note="离线模式仅执行提取规则回归，不调用模型。",
        )

    verification_items = merge_verification(
        model_items=model_items,
        extraction_fields=extraction.fields,
        archive_values=archive.get("values", {}),
        findings=findings,
    )
    summary = summarize(verification_items)
    elapsed = time.perf_counter() - started
    generated_at = datetime.now().astimezone()
    report = CaseReport(
        case_id=manifest.case_id,
        task_type=manifest.task_type,
        generated_at=generated_at,
        model=(
            tracker.settings.model
            if requested_mode in {"dual", "single", "adaptive"}
            else "offline-rules"
        ),
        mode=requested_mode,
        routing=routing,
        summary=summary,
        items=verification_items,
        rule_findings=findings,
        runtime_seconds=round(elapsed, 3),
        estimated_cost_cny=round(tracker.spent_cny, 8),
    )
    change_set = build_change_set(manifest.case_id, verification_items, generated_at)

    run_id = generated_at.strftime("%Y%m%d-%H%M%S") + f"-{manifest.case_id}-{requested_mode}"
    run_dir = output_root / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    _write_json(run_dir / "extraction.json", extraction.model_dump(mode="json"))
    _write_json(run_dir / "rule_findings.json", [item.model_dump(mode="json") for item in findings])
    _write_json(run_dir / "routing.json", routing.model_dump(mode="json"))
    _write_json(run_dir / "llm_calls.json", [item.model_dump(mode="json") for item in tracker.records])
    _write_json(run_dir / "report.json", report.model_dump(mode="json"))
    _write_json(run_dir / "changes.json", change_set.model_dump(mode="json"))
    (run_dir / "report.md").write_text(
        render_markdown_report(report, change_set, manifest),
        encoding="utf-8",
    )
    _write_json(
        run_dir / "run_manifest.json",
        {
            "case_file": str(case_path),
            "mode": requested_mode,
            "model": report.model,
            "case_id": manifest.case_id,
            "scenario": manifest.scenario,
            "budget_cny": tracker.settings.budget_cny,
            "spent_cny": report.estimated_cost_cny,
            "runtime_seconds": report.runtime_seconds,
            "routing": routing.model_dump(mode="json"),
        },
    )
    return report, change_set, run_dir


def _all_findings(extraction, manifest, archive, material_texts) -> list[RuleFinding]:
    findings = evaluate_rules(extraction, manifest, archive)
    findings.extend(scan_document_conflicts(material_texts))
    return deduplicate_findings(findings)


def apply_archive_context(extraction, archive: dict) -> None:
    """Fill values that come from the existing archive rather than source materials."""
    version = archive.get("archive_version") or archive.get("values", {}).get("archive_version")
    if not version:
        return
    current = extraction.fields.get("archive_version", ExtractedField())
    if current.value not in (None, ""):
        return
    extraction.fields["archive_version"] = ExtractedField(
        value=version,
        source={
            "document_id": "archive",
            "page": 1,
            "quote": f'"archive_version": "{version}"',
        },
        candidates=[],
        confidence=1.0,
        notes="档案版本来自既有档案元数据。",
    )


def merge_verification(
    *,
    model_items: list[ModelVerificationItem],
    extraction_fields: dict[str, ExtractedField],
    archive_values: dict,
    findings: list[RuleFinding],
) -> list[VerificationItem]:
    model_by_field = {item.field: item for item in model_items}
    grouped_findings = findings_by_field(findings)
    merged: list[VerificationItem] = []

    for field in FIELD_ORDER:
        extracted = extraction_fields.get(field, ExtractedField())
        field_findings = grouped_findings.get(field, [])
        detected_status = deterministic_status(field_findings)
        if extracted.value in (None, "") or extracted.source is None:
            detected_status = _max_status(detected_status, VerificationStatus.NEEDS_EVIDENCE)

        model_item = model_by_field.get(field)
        model_status = model_item.status if model_item else VerificationStatus.SUBMITABLE
        final_status = _max_status(model_status, detected_status)
        suggested = (
            model_item.suggested_value
            if model_item and model_item.suggested_value is not None
            else extracted.value
        )
        archive_value = archive_values.get(field)
        archive_differs = (
            archive_value is not None
            and normalized_value(suggested) != normalized_value(archive_value)
        )
        reasons: list[str] = []
        if (
            model_item
            and model_item.reason
            and not (
                model_item.reason == "材料与档案一致，来源定位完整。"
                and archive_differs
            )
        ):
            reasons.append(model_item.reason)
        for finding in field_findings:
            if finding.message not in reasons:
                reasons.append(finding.message)
        if not reasons:
            if archive_value is None:
                reasons.append("字段来源定位完整，且未触发确定性异常规则。")
            elif archive_differs:
                reasons.append("材料拟提交值与既有档案不同，且未触发确定性异常规则。")
            else:
                reasons.append("材料字段与既有档案一致，来源定位完整。")

        action = model_item.action if model_item and model_item.action else _default_action(final_status)
        merged.append(
            VerificationItem(
                field=field,
                label=FIELD_LABELS[field],
                proposed_value=extracted.value,
                archive_value=archive_values.get(field),
                source=(
                    model_item.source
                    if model_item and model_item.source_verified
                    else extracted.source
                ),
                status=final_status,
                reason="；".join(reasons),
                suggested_value=suggested,
                action=action,
                rule_ids=[finding.rule_id for finding in field_findings],
                independent_source_verified=bool(
                    model_item and model_item.source_verified
                ),
            )
        )
    return merged


def verification_source_findings(
    items: list[ModelVerificationItem],
) -> list[RuleFinding]:
    return [
        RuleFinding(
            rule_id="R011_UNVERIFIED_VERIFICATION_SOURCE",
            field=item.field,
            severity="warning",
            message="核查智能体返回的原文引用未能在对应材料中逐字确认。",
        )
        for item in items
        if item.source is not None and not item.source_verified
    ]


def _max_status(left: VerificationStatus, right: VerificationStatus) -> VerificationStatus:
    return left if STATUS_RANK[left] >= STATUS_RANK[right] else right


def summarize(items: list[VerificationItem]) -> VerificationSummary:
    counts = {status: 0 for status in VerificationStatus}
    for item in items:
        counts[item.status] += 1
    if counts[VerificationStatus.PROHIBITED]:
        action = "禁止提交：先修正校验失败或过期材料。"
    elif counts[VerificationStatus.NEEDS_EVIDENCE]:
        action = "建议补证后再提交。"
    elif counts[VerificationStatus.NEEDS_CONFIRMATION]:
        action = "建议客户经理确认后提交。"
    else:
        action = "全部字段可进入模拟变更集。"
    return VerificationSummary(
        submitable=counts[VerificationStatus.SUBMITABLE],
        needs_confirmation=counts[VerificationStatus.NEEDS_CONFIRMATION],
        needs_evidence=counts[VerificationStatus.NEEDS_EVIDENCE],
        prohibited=counts[VerificationStatus.PROHIBITED],
        total=len(items),
        overall_action=action,
    )


def build_change_set(case_id: str, items: list[VerificationItem],
                     generated_at: datetime) -> ChangeSet:
    operation_map = {
        VerificationStatus.PROHIBITED: "blocked",
        VerificationStatus.NEEDS_EVIDENCE: "supplement",
        VerificationStatus.NEEDS_CONFIRMATION: "review",
        VerificationStatus.SUBMITABLE: "update",
    }
    changes: list[ChangeEntry] = []
    for item in items:
        same = str(item.suggested_value) == str(item.archive_value)
        operation = "no_change" if item.status == VerificationStatus.SUBMITABLE and same else operation_map[item.status]
        changes.append(
            ChangeEntry(
                field=item.field,
                label=item.label,
                old_value=item.archive_value,
                proposed_value=item.suggested_value,
                operation=operation,
                status=item.status,
                reason=item.reason,
                source=item.source,
            )
        )
    return ChangeSet(case_id=case_id, generated_at=generated_at, changes=changes)


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
