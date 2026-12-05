from __future__ import annotations

import json
from pathlib import Path

from .models import CaseManifest


def load_manifest(case_path: Path) -> CaseManifest:
    return CaseManifest.model_validate_json(case_path.read_text(encoding="utf-8"))


def load_archive(case_path: Path, manifest: CaseManifest) -> dict:
    archive_path = (case_path.parent / manifest.archive_path).resolve()
    return json.loads(archive_path.read_text(encoding="utf-8"))


def load_material_texts(case_path: Path, manifest: CaseManifest) -> dict[str, str]:
    texts: dict[str, str] = {}
    for material in manifest.materials:
        path = (case_path.parent / material.path).resolve()
        texts[material.document_id] = read_material_text(path)
    return texts


def read_material_text(path: Path) -> str:
    """Extract inspectable text while preserving page markers for evidence."""
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise ValueError("PDF parsing requires the pypdf package") from exc
        reader = PdfReader(str(path))
        pages = []
        for index, page in enumerate(reader.pages, start=1):
            pages.append(f"--- PAGE {index} ---\n{page.extract_text() or ''}")
        return "\n".join(pages)
    if suffix in {".png", ".jpg", ".jpeg"}:
        return (
            "[图片材料已接收。当前规则演示不做OCR，"
            "相关字段应标记为需补证并由客户经理人工阅读。]"
        )
    return path.read_text(encoding="utf-8")
