from dual_agent.domain import is_valid_uscc, uscc_check_character
from dual_agent.agents import normalize_extraction_payload
from dual_agent.models import CandidateEvidence


def test_uscc_check_character() -> None:
    prefix = "913301126Q53GTH6B"
    assert uscc_check_character(prefix) == "J"
    assert is_valid_uscc(prefix + "J")


def test_invalid_uscc_is_rejected() -> None:
    assert not is_valid_uscc("913301126Q53GTH6BJ0")
    assert not is_valid_uscc("")
    assert not is_valid_uscc(None)


def test_candidate_evidence_ignores_optional_model_extensions() -> None:
    candidate = CandidateEvidence.model_validate(
        {
            "value": "示例地址",
            "source": {
                "document_id": "business_license",
                "page": 1,
                "quote": "注册地址：示例地址",
            },
            "confidence": 0.8,
            "notes": "模型附带的解释字段",
        }
    )

    assert candidate.value == "示例地址"


def test_extraction_payload_normalizes_flattened_candidate_sources() -> None:
    payload = {
        "fields": {
            "company_name": {
                "value": "示例公司",
                "document_id": "business_license",
                "page": 1,
                "quote": "企业名称：示例公司",
                "candidates": [
                    {
                        "value": "示例公司",
                        "document_id": "business_license",
                        "page": 1,
                        "quote": "企业名称：示例公司",
                        "confidence": 0.9,
                    }
                ],
            }
        }
    }

    normalized = normalize_extraction_payload(payload, "C-001")
    field = normalized["fields"]["company_name"]

    assert normalized["case_id"] == "C-001"
    assert field["source"]["document_id"] == "business_license"
    assert field["candidates"][0]["source"]["page"] == 1
