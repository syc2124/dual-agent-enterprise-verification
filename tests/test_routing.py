from pathlib import Path

from dual_agent.agents import HeuristicExtractor
from dual_agent.case_io import load_archive, load_manifest, load_material_texts
from dual_agent.generator import build_case
from dual_agent.models import ExtractionResult, ExtractedField, SourceReference
from dual_agent.pipeline import apply_archive_context
from dual_agent.routing import route_case
from dual_agent.rules import deduplicate_findings, evaluate_rules, scan_document_conflicts


def route_generated_case(tmp_path: Path, scenario: str):
    case_path = build_case(1, scenario, tmp_path) / "case.json"
    manifest = load_manifest(case_path)
    archive = load_archive(case_path, manifest)
    texts = load_material_texts(case_path, manifest)
    extraction = HeuristicExtractor().extract(
        manifest,
        texts,
        archive,
    )
    apply_archive_context(extraction, archive)
    findings = deduplicate_findings(
        evaluate_rules(extraction, manifest, archive)
        + scan_document_conflicts(texts)
    )
    return route_case(extraction, findings)


def test_clean_case_does_not_trigger_verification_agent(tmp_path: Path) -> None:
    decision = route_generated_case(tmp_path, "clean")

    assert decision.triggered is False
    assert decision.verification_agent_used is False
    assert decision.risk_level == "low"


def test_conflicting_evidence_triggers_high_risk_verification(tmp_path: Path) -> None:
    decision = route_generated_case(tmp_path, "address_conflict")

    assert decision.triggered is True
    assert decision.verification_agent_used is True
    assert decision.risk_level == "high"
    assert "R004_CONFLICTING_EVIDENCE" in {reason.code for reason in decision.reasons}


def test_missing_authorized_value_triggers_verification(tmp_path: Path) -> None:
    decision = route_generated_case(tmp_path, "missing_authorization")

    assert decision.triggered is True
    assert "R005_MISSING_VALUE" in {reason.code for reason in decision.reasons}


def test_low_confidence_triggers_verification() -> None:
    extraction = ExtractionResult(
        case_id="TEST",
        fields={
            "company_name": ExtractedField(
                value="示例公司",
                source=SourceReference(document_id="business_license", page=1, quote="示例公司"),
                confidence=0.4,
            )
        },
    )

    decision = route_case(extraction, [])

    assert decision.triggered is True
    assert "LOW_CONFIDENCE_THRESHOLD" in {reason.code for reason in decision.reasons}


def test_local_document_scan_recovers_conflict_missed_by_extraction() -> None:
    extraction = ExtractionResult(
        case_id="TEST",
        fields={
            "business_address": ExtractedField(
                value="地址 A",
                source=SourceReference(
                    document_id="change_application",
                    page=1,
                    quote="经营地址：地址 A",
                ),
                confidence=0.95,
            )
        },
    )
    material_texts = {
        "business_premises_proof": "经营地址：地址 A\n",
        "change_application": "经营地址：地址 B\n",
    }
    findings = scan_document_conflicts(material_texts)
    decision = route_case(extraction, findings)

    assert decision.triggered is True
    assert "R004_CONFLICTING_EVIDENCE" in {reason.code for reason in decision.reasons}
