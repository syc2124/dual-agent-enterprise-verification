from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from .case_io import load_manifest


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def freeze_dataset(data_dir: Path, output_dir: Path) -> dict:
    data_dir = data_dir.resolve()
    case_paths = sorted(data_dir.glob("*/case.json"))
    if not case_paths:
        raise ValueError(f"no case.json files found under {data_dir}")
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"freeze output directory is not empty: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)

    cases: list[dict] = []
    checksum_lines: list[str] = []
    scenarios: Counter[str] = Counter()
    for case_path in case_paths:
        case_dir = case_path.parent
        manifest = load_manifest(case_path)
        files = []
        for path in sorted(case_dir.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(data_dir).as_posix()
            file_hash = sha256_file(path)
            files.append({"path": relative, "sha256": file_hash})
            checksum_lines.append(f"{file_hash}  {relative}")
        case_digest = hashlib.sha256(
            json.dumps(files, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        cases.append(
            {
                "case_id": manifest.case_id,
                "scenario": manifest.scenario,
                "case_digest": case_digest,
                "files": files,
            }
        )
        scenarios[manifest.scenario] += 1

    dataset_digest = hashlib.sha256(
        json.dumps(cases, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    freeze = {
        "dataset_name": data_dir.name,
        "frozen_at": datetime.now().astimezone().isoformat(),
        "case_count": len(cases),
        "scenario_counts": dict(sorted(scenarios.items())),
        "dataset_sha256": dataset_digest,
        "cases": cases,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(freeze, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "SHA256SUMS.txt").write_text(
        "\n".join(checksum_lines) + "\n",
        encoding="utf-8",
    )
    return freeze


def verify_frozen_dataset(data_dir: Path, freeze_manifest: Path) -> dict:
    freeze = json.loads(freeze_manifest.read_text(encoding="utf-8"))
    data_dir = data_dir.resolve()
    actual_cases: list[dict] = []
    for frozen_case in freeze["cases"]:
        case_id = frozen_case["case_id"]
        actual_files = []
        for expected in frozen_case["files"]:
            path = data_dir / expected["path"]
            if not path.is_file():
                raise ValueError(f"frozen file is missing: {expected['path']}")
            actual_hash = sha256_file(path)
            if actual_hash != expected["sha256"]:
                raise ValueError(f"frozen file changed for case {case_id}: {expected['path']}")
            actual_files.append({"path": expected["path"], "sha256": actual_hash})
        actual_cases.append(
            {
                "case_id": case_id,
                "scenario": frozen_case["scenario"],
                "case_digest": hashlib.sha256(
                    json.dumps(actual_files, ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest(),
                "files": actual_files,
            }
        )
    actual_digest = hashlib.sha256(
        json.dumps(actual_cases, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    if actual_digest != freeze["dataset_sha256"]:
        raise ValueError("frozen dataset digest does not match")
    return freeze
