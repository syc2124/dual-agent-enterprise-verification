from pathlib import Path

from dual_agent.generator import (
    SCENARIOS,
    export_public_example,
    generate_dataset,
    generate_standard_dataset,
)
from dual_agent.models import CaseManifest, FIELD_ORDER


def test_public_example_contains_required_files(tmp_path: Path) -> None:
    case_dir = export_public_example(tmp_path)
    manifest = CaseManifest.model_validate_json((case_dir / "case.json").read_text(encoding="utf-8"))

    assert manifest.case_id == "C-001"
    assert manifest.scenario == "clean"
    assert len(manifest.materials) == 4
    assert (case_dir / "archive.json").exists()
    assert all((case_dir / material.path).exists() for material in manifest.materials)


def test_standard_dataset_has_20_development_and_40_test_cases(tmp_path: Path) -> None:
    generated = generate_standard_dataset(tmp_path)

    assert len(generated["development"]) == 20
    assert len(generated["test"]) == 40
    assert all(path.joinpath("case.json").exists() for path in generated["development"])
    assert all(path.joinpath("case.json").exists() for path in generated["test"])


def test_generated_cases_cover_all_scenarios(tmp_path: Path) -> None:
    cases = generate_dataset(tmp_path, len(SCENARIOS), "MATRIX", 42)
    manifests = [
        CaseManifest.model_validate_json((case / "case.json").read_text(encoding="utf-8"))
        for case in cases
    ]

    assert {manifest.scenario for manifest in manifests} == set(SCENARIOS)
    assert all(len(FIELD_ORDER) == 20 for _ in manifests)
