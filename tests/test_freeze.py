from pathlib import Path

import pytest

from dual_agent.freeze import freeze_dataset, verify_frozen_dataset
from dual_agent.generator import generate_dataset


def test_freeze_dataset_records_and_verifies_all_files(tmp_path: Path) -> None:
    data_dir = tmp_path / "test"
    generate_dataset(data_dir, 2, "TEST", 20261204)
    freeze_dir = tmp_path / "freeze"

    metadata = freeze_dataset(data_dir, freeze_dir)
    verified = verify_frozen_dataset(data_dir, freeze_dir / "manifest.json")

    assert metadata["case_count"] == 2
    assert verified["dataset_sha256"] == metadata["dataset_sha256"]
    assert (freeze_dir / "SHA256SUMS.txt").exists()


def test_frozen_dataset_detects_changed_material(tmp_path: Path) -> None:
    data_dir = tmp_path / "test"
    generate_dataset(data_dir, 1, "TEST", 20261204)
    freeze_dir = tmp_path / "freeze"
    freeze_dataset(data_dir, freeze_dir)

    material = next((data_dir / "TEST-001" / "materials").glob("*.txt"))
    material.write_text(material.read_text(encoding="utf-8") + "\n被修改\n", encoding="utf-8")

    with pytest.raises(ValueError, match="frozen file changed"):
        verify_frozen_dataset(data_dir, freeze_dir / "manifest.json")
