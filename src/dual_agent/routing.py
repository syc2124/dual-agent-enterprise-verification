from __future__ import annotations

from .models import (
    ExtractionResult,
    FieldKey,
    RuleFinding,
    RoutingDecision,
    RoutingReason,
)

ROUTING_RULE_IDS = {
    "R004_CONFLICTING_EVIDENCE": ("high", "不同材料给出冲突取值"),
    "R005_MISSING_VALUE": ("medium", "字段缺少可提交值"),
    "R006_MISSING_SOURCE": ("high", "字段缺少文件、页码或原文证据"),
    "R009_LOW_CONFIDENCE": ("medium", "提取置信度偏低"),
}

CONFIDENCE_THRESHOLD = 0.75
HIGH_RISK_FIELDS = {
    FieldKey.UNIFIED_SOCIAL_CREDIT_CODE,
    FieldKey.LEGAL_REPRESENTATIVE,
    FieldKey.ID_NUMBER,
    FieldKey.BANK_NAME,
    FieldKey.BANK_ACCOUNT,
}
HIGH_RISK_ARCHIVE_FIELDS = {
    FieldKey.BANK_NAME,
    FieldKey.BANK_ACCOUNT,
}


def route_case(
    extraction: ExtractionResult,
    findings: list[RuleFinding],
) -> RoutingDecision:
    reasons: list[RoutingReason] = []
    for finding in findings:
        policy = ROUTING_RULE_IDS.get(finding.rule_id)
        if (
            finding.rule_id == "R007_ARCHIVE_CONFLICT"
            and finding.field in HIGH_RISK_ARCHIVE_FIELDS
        ):
            reasons.append(
                RoutingReason(
                    code="HIGH_RISK_ARCHIVE_CONFLICT",
                    field=finding.field,
                    message=f"银行高风险字段超出本次变更范围：{finding.message}",
                )
            )
            continue
        if not policy:
            continue
        _, message = policy
        reasons.append(
            RoutingReason(
                code=finding.rule_id,
                field=finding.field,
                message=f"{message}：{finding.message}",
            )
        )

    for field, extracted in extraction.fields.items():
        if extracted.value not in (None, "") and 0.0 < extracted.confidence < CONFIDENCE_THRESHOLD:
            reasons.append(
                RoutingReason(
                    code="LOW_CONFIDENCE_THRESHOLD",
                    field=field,
                    message=f"提取置信度 {extracted.confidence:.2f} 低于阈值 {CONFIDENCE_THRESHOLD:.2f}",
                )
            )

    high_risk_codes = {
        reason.code for reason in reasons if _risk_level_for_code(reason.code) == "high"
    }
    if any(field in HIGH_RISK_FIELDS for field in _fields_from_reasons(reasons)):
        high_risk_codes.add("HIGH_RISK_FIELD")
    triggered = bool(reasons)
    return RoutingDecision(
        policy_version="risk-router-v1",
        triggered=triggered,
        risk_level="high" if triggered and high_risk_codes else "medium" if triggered else "low",
        reasons=reasons,
        verification_agent_used=triggered,
        note=(
            "高风险或歧义字段已升级核查智能体。"
            if triggered
            else "未发现需要第二次独立判断的歧义，使用单模型提取与确定性规则。"
        ),
    )


def _risk_level_for_code(code: str) -> str:
    for rule_id, (level, _) in ROUTING_RULE_IDS.items():
        if code == rule_id:
            return level
    return "medium"


def _fields_from_reasons(reasons: list[RoutingReason]) -> set[str]:
    return {reason.field for reason in reasons if reason.field}
