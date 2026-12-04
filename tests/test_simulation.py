import json
from pathlib import Path

import pytest

from dual_agent.config import Settings
from dual_agent.generator import export_public_example
from dual_agent.pipeline import run_case
from dual_agent.simulation import (
    SimulationError,
    build_confirmation_pack,
    simulate_commit,
)


def prepare_run(tmp_path: Path):
    case_dir = export_public_example(tmp_path / "examples")
    settings = Settings(
        api_key=None,
        model="offline-rules",
        base_url="https://api.deepseek.com",
        budget_cny=3.0,
        input_cny_per_mtok=2.0,
        output_cny_per_mtok=8.0,
        timeout_seconds=10.0,
    )
    report, changes, run_dir = run_case(
        case_dir / "case.json",
        tmp_path / "runs",
        mode="offline",
        settings=settings,
    )
    return case_dir, run_dir


def test_confirmation_requires_submitable_update(tmp_path: Path) -> None:
    _, run_dir = prepare_run(tmp_path)

    with pytest.raises(SimulationError, match="not eligible"):
        build_confirmation_pack(run_dir, fields=["revenue"])

    pack = build_confirmation_pack(run_dir)
    assert pack.fields
    assert all(item.field != "revenue" for item in pack.fields)


def test_simulated_commit_writes_copy_and_verifies_readback(tmp_path: Path) -> None:
    case_dir, run_dir = prepare_run(tmp_path)
    original_archive_path = case_dir / "archive.json"
    original_bytes = original_archive_path.read_bytes()
    pack = build_confirmation_pack(run_dir, confirmed_by="test-reviewer")
    confirmation_path = tmp_path / "confirmation.json"
    confirmation_path.write_text(pack.model_dump_json(indent=2), encoding="utf-8")

    audit, commit_dir = simulate_commit(
        run_dir,
        confirmation_path,
        tmp_path / "simulations",
    )

    assert audit.status == "readback_verified"
    assert audit.readback_verified is True
    assert audit.previous_version == "v7"
    assert audit.committed_version == "v8"
    assert original_archive_path.read_bytes() == original_bytes
    assert (commit_dir / "archive_before.json").exists()
    assert (commit_dir / "archive_after.json").exists()
    assert (commit_dir / "readback.json").exists()
    readback = json.loads((commit_dir / "readback.json").read_text(encoding="utf-8"))
    assert readback["verified"] is True
    assert readback["mismatches"] == []


def test_duplicate_confirmation_is_ignored(tmp_path: Path) -> None:
    _, run_dir = prepare_run(tmp_path)
    pack = build_confirmation_pack(run_dir)
    confirmation_path = tmp_path / "confirmation.json"
    confirmation_path.write_text(pack.model_dump_json(indent=2), encoding="utf-8")
    output_dir = tmp_path / "simulations"

    first, _ = simulate_commit(run_dir, confirmation_path, output_dir)
    second, second_dir = simulate_commit(run_dir, confirmation_path, output_dir)

    assert first.commit_id == second.commit_id
    assert second.status == "duplicate_ignored"
    assert len(list(output_dir.glob("sim-*"))) == 1
    assert (second_dir / "audit.json").exists()


def test_stale_archive_version_is_rejected(tmp_path: Path) -> None:
    _, run_dir = prepare_run(tmp_path)
    pack = build_confirmation_pack(run_dir)
    stale = pack.model_copy(update={"archive_version": "v6"})
    confirmation_path = tmp_path / "confirmation.json"
    confirmation_path.write_text(stale.model_dump_json(indent=2), encoding="utf-8")

    with pytest.raises(SimulationError, match="archive version changed"):
        simulate_commit(run_dir, confirmation_path, tmp_path / "simulations")
