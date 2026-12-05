from __future__ import annotations

from collections import defaultdict
from datetime import date

from .domain import is_valid_uscc, normalized_value, parse_iso_date
from .models import (
    CaseManifest,
    DocumentType,
    ExtractionResult,
    FieldKey,
    FIELD_LABELS,
    RuleFinding,
    Severity,
    VerificationStatus,
)

DOCUMENT_FIELD_MAP: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.BUSINESS_LICENSE: (
        FieldKey.COMPANY_NAME,
        FieldKey.UNIFIED_SOCIAL_CREDIT_CODE,
        FieldKey.REGISTERED_ADDRESS,
        FieldKey.LEGAL_REPRESENTATIVE,
    ),
    DocumentType.BUSINESS_PREMISES_PROOF: (
        FieldKey.BUSINESS_ADDRESS,
        FieldKey.CONTACT_PERSON,
        FieldKey.CONTACT_PHONE,
    ),
    DocumentType.CHANGE_APPLICATION: (
        FieldKey.BUSINESS_ADDRESS,
        FieldKey.CONTACT_PHONE,
        FieldKey.BANK_NAME,
        FieldKey.BANK_ACCOUNT,
    ),
    DocumentType.AUTHORIZATION_LETTER: (
        FieldKey.ID_NUMBER,
        FieldKey.CONTACT_PERSON,
        FieldKey.CONTACT_PHONE,
    ),
}

EVIDENCE_RULE_IDS = {
    "R001_MISSING_DOCUMENT",
    "R005_MISSING_VALUE",
    "R006_MISSING_SOURCE",
    "R008_PERIOD_TOO_COARSE",
    "R011_UNVERIFIED_VERIFICATION_SOURCE",
}
CONFIRMATION_RULE_IDS = {
    "R004_CONFLICTING_EVIDENCE",
    "R007_ARCHIVE_CONFLICT",
    "R009_LOW_CONFIDENCE",
    "R010_STALE_MATERIAL_DATE",
}

FIELD_CHANGE_TERMS = {
    FieldKey.CONTACT_PERSON: ("联系人",),
    FieldKey.CONTACT_PHONE: ("电话", "联系电话"),
    FieldKey.BANK_NAME: ("开户行", "开户银行"),
    FieldKey.BANK_ACCOUNT: ("账号", "银行账号"),
    FieldKey.REVENUE: ("营业收入", "收入"),
}

DOCUMENT_LABEL_TO_FIELD = {
    label: str(field) for field, label in FIELD_LABELS.items()
}


def scan_document_conflicts(material_texts: dict[str, str]) -> list[RuleFinding]:
    """Detect conflicting labelled values independently of model extraction."""
    values_by_field: dict[str, dict[str, set[str]]] = defaultdict(
        lambda: defaultdict(set)
    )
    for document_id, text in material_texts.items():
        for line in text.splitlines():
            if "：" not in line:
                continue
            label, value = (part.strip() for part in line.split("：", 1))
            field = DOCUMENT_LABEL_TO_FIELD.get(label)
            if field and value:
                values_by_field[field][document_id].add(normalized_value(value))

    findings: list[RuleFinding] = []
    for field, document_values in values_by_field.items():
        values = {
            value
            for document_set in document_values.values()
            for value in document_set
            if value
        }
        if len(values) <= 1:
            continue
        documents = ", ".join(sorted(document_values))
        findings.append(
            RuleFinding(
                rule_id="R004_CONFLICTING_EVIDENCE",
                field=field,
                severity=Severity.WARNING,
                message=f"独立原文扫描发现不同材料取值冲突：{documents}。",
            )
        )
    return findings


def deduplicate_findings(findings: list[RuleFinding]) -> list[RuleFinding]:
    result: list[RuleFinding] = []
    seen: set[tuple[str, str | None, str | None]] = set()
    for finding in findings:
        key = (finding.rule_id, finding.field, finding.document_id)
        if key in seen:
            continue
        seen.add(key)
        result.append(finding)
    return result


def evaluate_rules(extraction: ExtractionResult, manifest: CaseManifest,
                   archive: dict) -> list[RuleFinding]:
    findings: list[RuleFinding] = []
    present_types = {material.document_type for material in manifest.materials}

    for document_type in DocumentType:
        if document_type in present_types:
            continue
        for field in DOCUMENT_FIELD_MAP[document_type]:
            findings.append(
                RuleFinding(
                    rule_id="R001_MISSING_DOCUMENT",
                    field=str(field),
                    document_id=str(document_type),
                    severity=Severity.WARNING,
                    message=f"缺少必需材料：{document_type}，相关字段不能直接提交。",
                )
            )

    uscc = extraction.fields.get(FieldKey.UNIFIED_SOCIAL_CREDIT_CODE)
    if uscc and uscc.value and not is_valid_uscc(str(uscc.value)):
        findings.append(
            RuleFinding(
                rule_id="R002_INVALID_USCC",
                field=FieldKey.UNIFIED_SOCIAL_CREDIT_CODE,
                severity=Severity.CRITICAL,
                message="统一社会信用代码校验位不通过，禁止写入。",
            )
        )

    for material in manifest.materials:
        if material.valid_until and material.valid_until < manifest.as_of_date:
            for field in DOCUMENT_FIELD_MAP[material.document_type]:
                findings.append(
                    RuleFinding(
                        rule_id="R003_EXPIRED_MATERIAL",
                        field=str(field),
                        document_id=material.document_id,
                        severity=Severity.CRITICAL,
                        message=f"{material.title}已于 {material.valid_until.isoformat()} 过期。",
                    )
                )

    for field, extracted in extraction.fields.items():
        distinct_values = {
            normalized_value(candidate.value)
            for candidate in extracted.candidates
            if normalized_value(candidate.value)
        }
        if len(distinct_values) > 1:
            findings.append(
                RuleFinding(
                    rule_id="R004_CONFLICTING_EVIDENCE",
                    field=field,
                    severity=Severity.WARNING,
                    message="不同材料给出了不一致的取值，需要人工确认。",
                )
            )
        if extracted.value in (None, ""):
            findings.append(
                RuleFinding(
                    rule_id="R005_MISSING_VALUE",
                    field=field,
                    severity=Severity.WARNING,
                    message="未从材料中提取到该字段值。",
                )
            )
        elif extracted.source is None:
            findings.append(
                RuleFinding(
                    rule_id="R006_MISSING_SOURCE",
                    field=field,
                    severity=Severity.WARNING,
                    message="字段有值但缺少文件、页码或原文定位。",
                )
            )
        if 0.0 < extracted.confidence < 0.55:
            findings.append(
                RuleFinding(
                    rule_id="R009_LOW_CONFIDENCE",
                    field=field,
                    severity=Severity.WARNING,
                    message=f"提取置信度较低（{extracted.confidence:.2f}）。",
                )
            )

    period = extraction.fields.get(FieldKey.STATISTICAL_PERIOD)
    if period and period.value and any(marker in str(period.value) for marker in ("季度", "Q1", "Q2", "Q3", "Q4")):
        for field in (FieldKey.STATISTICAL_PERIOD, FieldKey.REVENUE):
            findings.append(
                RuleFinding(
                    rule_id="R008_PERIOD_TOO_COARSE",
                    field=field,
                    severity=Severity.WARNING,
                    message="统计期间为季度，不能直接作为年度营业收入依据。",
                )
            )

    archive_values = archive.get("values", {})
    for field in (
        FieldKey.CONTACT_PERSON,
        FieldKey.CONTACT_PHONE,
        FieldKey.BANK_NAME,
        FieldKey.BANK_ACCOUNT,
        FieldKey.REVENUE,
    ):
        if not archive_values:
            continue
        extracted = extraction.fields.get(field)
        if not extracted or extracted.value in (None, ""):
            continue
        if field == FieldKey.REVENUE and any(
            finding.rule_id == "R008_PERIOD_TOO_COARSE" and finding.field == FieldKey.REVENUE
            for finding in findings
        ):
            continue
        old_value = archive_values.get(field)
        if normalized_value(extracted.value) == normalized_value(old_value):
            continue
        source_type = _source_document_type(extracted, manifest)
        task_authorizes_change = any(
            term in manifest.task_type for term in FIELD_CHANGE_TERMS[field]
        )
        if (
            source_type not in {DocumentType.CHANGE_APPLICATION, DocumentType.AUTHORIZATION_LETTER}
            or not task_authorizes_change
        ):
            findings.append(
                RuleFinding(
                    rule_id="R007_ARCHIVE_CONFLICT",
                    field=str(field),
                    severity=Severity.WARNING,
                    message="该字段与既有档案不同，但本次业务任务未明确授权修改该字段。",
                )
            )

    material_date = extraction.fields.get(FieldKey.MATERIAL_DATE)
    archive_material_date = parse_iso_date(archive_values.get(FieldKey.MATERIAL_DATE))
    extracted_material_date = parse_iso_date(
        material_date.value if material_date else None
    )
    if extracted_material_date and archive_material_date and extracted_material_date < archive_material_date:
        findings.append(
            RuleFinding(
                rule_id="R010_STALE_MATERIAL_DATE",
                field=FieldKey.MATERIAL_DATE,
                severity=Severity.WARNING,
                message="新材料日期早于既有档案日期，需要核实材料是否使用错误或过期。",
            )
        )

    address = extraction.fields.get(FieldKey.BUSINESS_ADDRESS)
    if address and address.value:
        if _source_document_type(address, manifest) == DocumentType.BUSINESS_LICENSE and manifest.task_type == "经营地址变更":
            findings.append(
                RuleFinding(
                    rule_id="R004_CONFLICTING_EVIDENCE",
                    field=FieldKey.BUSINESS_ADDRESS,
                    severity=Severity.WARNING,
                    message="营业执照仍为注册地址，经营地址变更应由场所证明和变更申请共同佐证。",
                )
            )

    return findings


def _source_document_type(extracted, manifest: CaseManifest) -> DocumentType | None:
    if extracted.source is None:
        return None
    for material in manifest.materials:
        if material.document_id == extracted.source.document_id:
            return material.document_type
    return None


def findings_by_field(findings: list[RuleFinding]) -> dict[str, list[RuleFinding]]:
    grouped: dict[str, list[RuleFinding]] = defaultdict(list)
    for finding in findings:
        if finding.field:
            grouped[finding.field].append(finding)
    return dict(grouped)


def deterministic_status(findings: list[RuleFinding]) -> VerificationStatus:
    if any(finding.severity == Severity.CRITICAL for finding in findings):
        return VerificationStatus.PROHIBITED
    rule_ids = {finding.rule_id for finding in findings}
    if rule_ids & CONFIRMATION_RULE_IDS:
        return VerificationStatus.NEEDS_CONFIRMATION
    if rule_ids & EVIDENCE_RULE_IDS:
        return VerificationStatus.NEEDS_EVIDENCE
    return VerificationStatus.SUBMITABLE


def choose_material_date(manifest: CaseManifest) -> date:
    dates = [material.document_date for material in manifest.materials if material.document_date]
    return max(dates) if dates else manifest.as_of_date
