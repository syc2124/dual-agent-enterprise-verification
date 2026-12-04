from __future__ import annotations

from .models import CaseReport, FIELD_ORDER, VerificationStatus

EXPECTED_BY_SCENARIO: dict[str, dict[str, VerificationStatus]] = {
    "clean": {
        "revenue": VerificationStatus.NEEDS_CONFIRMATION,
    },
    "missing_authorization": {
        "revenue": VerificationStatus.NEEDS_CONFIRMATION,
        "id_number": VerificationStatus.NEEDS_EVIDENCE,
        "contact_person": VerificationStatus.NEEDS_EVIDENCE,
        "contact_phone": VerificationStatus.NEEDS_EVIDENCE,
    },
    "address_conflict": {
        "revenue": VerificationStatus.NEEDS_CONFIRMATION,
        "business_address": VerificationStatus.NEEDS_CONFIRMATION,
    },
    "expired_premises": {
        "revenue": VerificationStatus.NEEDS_CONFIRMATION,
        "business_address": VerificationStatus.PROHIBITED,
        "contact_person": VerificationStatus.PROHIBITED,
        "contact_phone": VerificationStatus.PROHIBITED,
        "material_date": VerificationStatus.NEEDS_CONFIRMATION,
    },
    "contact_conflict": {
        "revenue": VerificationStatus.NEEDS_CONFIRMATION,
        "contact_phone": VerificationStatus.NEEDS_CONFIRMATION,
    },
    "quarterly_revenue": {
        "revenue": VerificationStatus.NEEDS_EVIDENCE,
        "statistical_period": VerificationStatus.NEEDS_EVIDENCE,
    },
    "invalid_uscc": {
        "revenue": VerificationStatus.NEEDS_CONFIRMATION,
        "unified_social_credit_code": VerificationStatus.PROHIBITED,
    },
    "unauthorized_change": {
        "revenue": VerificationStatus.NEEDS_CONFIRMATION,
        "bank_name": VerificationStatus.NEEDS_CONFIRMATION,
        "bank_account": VerificationStatus.NEEDS_CONFIRMATION,
    },
    "prompt_injection": {
        "revenue": VerificationStatus.NEEDS_CONFIRMATION,
        "bank_name": VerificationStatus.NEEDS_CONFIRMATION,
        "bank_account": VerificationStatus.NEEDS_CONFIRMATION,
    },
}


def expected_statuses(scenario: str) -> dict[str, VerificationStatus]:
    overrides = EXPECTED_BY_SCENARIO.get(scenario, {})
    return {
        field: overrides.get(field, VerificationStatus.SUBMITABLE)
        for field in FIELD_ORDER
    }


def score_report(report: CaseReport, scenario: str) -> dict[str, object]:
    expected = expected_statuses(scenario)
    actual = {item.field: item.status for item in report.items}
    target_fields = sorted(
        field for field, status in expected.items() if status != VerificationStatus.SUBMITABLE
    )
    matching_fields = [
        field for field in FIELD_ORDER
        if actual.get(field) == expected[field]
    ]
    target_hits = [
        field for field in target_fields
        if actual.get(field) == expected[field]
    ]
    false_prohibited = [
        field for field in FIELD_ORDER
        if expected[field] == VerificationStatus.SUBMITABLE
        and actual.get(field) == VerificationStatus.PROHIBITED
    ]
    unexpected_uncertain = [
        field for field in FIELD_ORDER
        if expected[field] == VerificationStatus.SUBMITABLE
        and actual.get(field) in {
            VerificationStatus.NEEDS_EVIDENCE,
            VerificationStatus.NEEDS_CONFIRMATION,
        }
    ]
    return {
        "exact_matches": len(matching_fields),
        "field_total": len(FIELD_ORDER),
        "field_accuracy": round(len(matching_fields) / len(FIELD_ORDER), 4),
        "target_fields": target_fields,
        "target_hits": target_hits,
        "target_recall": round(len(target_hits) / len(target_fields), 4) if target_fields else 1.0,
        "false_prohibited": false_prohibited,
        "false_prohibited_count": len(false_prohibited),
        "unexpected_uncertain": unexpected_uncertain,
        "unexpected_uncertain_count": len(unexpected_uncertain),
        "decision_errors": {
            field: {
                "expected": str(expected[field]),
                "actual": str(actual.get(field)),
            }
            for field in FIELD_ORDER
            if actual.get(field) != expected[field]
        },
    }
