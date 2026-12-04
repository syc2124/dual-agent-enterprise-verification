import json
from pathlib import Path

from dual_agent.agents import ExtractionAgent, HeuristicExtractor, VerificationAgent
from dual_agent.case_io import load_archive, load_manifest, load_material_texts
from dual_agent.generator import build_case


class CapturingClient:
    model = "test-model"

    def __init__(self, response: dict):
        self.response = response
        self.calls = []

    def chat_json(self, *, agent, system, user, max_tokens=4000):
        self.calls.append(
            {
                "agent": agent,
                "system": system,
                "user": user,
                "max_tokens": max_tokens,
            }
        )
        return self.response


def test_verification_agent_receives_original_materials_and_validates_quote(tmp_path: Path) -> None:
    case_path = build_case(1, "clean", tmp_path) / "case.json"
    manifest = load_manifest(case_path)
    archive = load_archive(case_path, manifest)
    texts = load_material_texts(case_path, manifest)
    extraction = HeuristicExtractor().extract(manifest, texts, archive)
    company_name = extraction.fields["company_name"].value
    response = {
        "items": [
            {
                "field": "company_name",
                "status": "submitable",
                "reason": "营业执照原文一致",
                "suggested_value": company_name,
                "action": "确认后进入模拟变更集",
                "source": {
                    "document_id": "business_license",
                    "page": 1,
                    "quote": f"企业名称：{company_name}",
                },
            }
        ]
    }
    client = CapturingClient(response)
    material_texts = dict(texts)
    material_texts["business_license"] += "\nVERIFIER_SOURCE_MARKER\n"

    items = VerificationAgent(client).verify(
        manifest,
        extraction,
        archive,
        [],
        material_texts,
    )

    assert len(client.calls) == 1
    assert client.calls[0]["agent"] == "verification_agent"
    assert "VERIFIER_SOURCE_MARKER" in client.calls[0]["user"]
    assert items[0].source_verified is True


def test_verification_agent_marks_invented_quote_as_unverified(tmp_path: Path) -> None:
    case_path = build_case(1, "clean", tmp_path) / "case.json"
    manifest = load_manifest(case_path)
    archive = load_archive(case_path, manifest)
    texts = load_material_texts(case_path, manifest)
    extraction = HeuristicExtractor().extract(manifest, texts, archive)
    client = CapturingClient(
        {
            "items": [
                {
                    "field": "company_name",
                    "status": "submitable",
                    "reason": "模型声称与原文一致",
                    "suggested_value": extraction.fields["company_name"].value,
                    "action": "确认",
                    "source": {
                        "document_id": "business_license",
                        "page": 1,
                        "quote": "这段文字并不存在于材料中",
                    },
                }
            ]
        }
    )

    items = VerificationAgent(client).verify(
        manifest,
        extraction,
        archive,
        [],
        texts,
    )

    assert items[0].source_verified is False
