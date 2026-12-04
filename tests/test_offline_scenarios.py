from pathlib import Path

import pytest

from dual_agent.agents import HeuristicExtractor
from dual_agent.case_io import load_archive, load_manifest, load_material_texts
from dual_agent.generator import build_case
from dual_agent.models import VerificationStatus
from dual_agent.pipeline import apply_archive_context, merge_verification
from dual_agent.rules import evaluate_rules
from dual_agent.agents import RuleOnlyVerifier


def run_offline_rules(case_path: Path):
    manifest = load_manifest(case_path)
    archive = load_archive(case_path, manifest)
    texts = load_material_texts(case_path, manifest)
    extraction = HeuristicExtractor().extract(manifest, texts, archive)
    apply_archive_context(extraction, archive)
    findings = evaluate_rules(extraction, manifest, archive)
    items = RuleOnlyVerifier().verify(extraction, findings)
    merged = merge_verification(
        model_items=items,
        extraction_fields=extraction.fields,
        archive_values=archive["values"],
        findings=findings,
    )
    return {item.field: item for item in merged}, findings


def test_clean_case_flags_unsupported_revenue_change(tmp_path: Path) -> None:
    item_map, findings = run_offline_rules(build_case(1, "clean", tmp_path) / "case.json")

    assert len(item_map) == 20
    assert [finding.rule_id for finding in findings] == ["R007_ARCHIVE_CONFLICT"]
    assert item_map["revenue"].status == VerificationStatus.NEEDS_CONFIRMATION
    assert sum(
        item.status == VerificationStatus.SUBMITABLE for item in item_map.values()
    ) == 19


@pytest.mark.parametrize(
    ("scenario", "field", "status"),
    [
        ("missing_authorization", "id_number", VerificationStatus.NEEDS_EVIDENCE),
        ("address_conflict", "business_address", VerificationStatus.NEEDS_CONFIRMATION),
        ("expired_premises", "business_address", VerificationStatus.PROHIBITED),
        ("contact_conflict", "contact_phone", VerificationStatus.NEEDS_CONFIRMATION),
        ("quarterly_revenue", "statistical_period", VerificationStatus.NEEDS_EVIDENCE),
        ("invalid_uscc", "unified_social_credit_code", VerificationStatus.PROHIBITED),
    ],
)
def test_business_rule_scenarios(tmp_path: Path, scenario: str, field: str,
                                status: VerificationStatus) -> None:
    item_map, findings = run_offline_rules(build_case(1, scenario, tmp_path) / "case.json")

    assert findings
    assert item_map[field].status == status
