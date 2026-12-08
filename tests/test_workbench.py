import io
import json
from pathlib import Path

from dual_agent.webapp import create_app


def create_test_task(client, scenario: str):
    return client.post(
        "/api/tasks",
        json={
            "scenario": scenario,
            "customer_name": "测试企业有限公司",
            "business_type": "新客户建档" if scenario == "new_record" else "经营地址变更",
            "description": "测试任务",
            "authorized_fields": (
                ["company_name", "business_address"]
                if scenario == "new_record"
                else ["business_address"]
            ),
        },
    )


def upload_required_materials(client, task_id: str):
    for document_type in (
        "business_license",
        "business_premises_proof",
        "change_application",
        "authorization_letter",
    ):
        response = client.post(
            f"/api/tasks/{task_id}/materials/{document_type}",
            data={"file": (io.BytesIO(b"test document"), f"{document_type}.txt")},
            content_type="multipart/form-data",
        )
        assert response.status_code == 200


def test_new_record_task_requires_materials_but_not_archive(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    response = create_test_task(client, "new_record")
    assert response.status_code == 201
    task = response.get_json()
    assert task["readiness"]["archive_required"] is False
    assert task["readiness"]["ready"] is False

    upload_required_materials(client, task["task_id"])
    updated = client.get(f"/api/tasks/{task['task_id']}").get_json()
    assert updated["readiness"]["ready"] is True

    started = client.post(f"/api/tasks/{task['task_id']}/start")
    assert started.status_code == 200
    assert started.get_json()["status"] == "ready_for_verification"


def test_update_task_requires_archive_and_valid_json(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = create_test_task(client, "information_update").get_json()
    upload_required_materials(client, task["task_id"])

    not_ready = client.get(f"/api/tasks/{task['task_id']}").get_json()
    assert not_ready["readiness"]["ready"] is False
    assert not_ready["readiness"]["archive_required"] is True
    blocked = client.post(f"/api/tasks/{task['task_id']}/start")
    assert blocked.status_code == 409

    invalid = client.post(
        f"/api/tasks/{task['task_id']}/archive",
        data={"file": (io.BytesIO(b"not json"), "archive.json")},
        content_type="multipart/form-data",
    )
    assert invalid.status_code == 400

    archive = {"archive_version": "v7", "values": {"company_name": "测试企业有限公司"}}
    upload = client.post(
        f"/api/tasks/{task['task_id']}/archive",
        data={"file": (io.BytesIO(json.dumps(archive).encode()), "archive.json")},
        content_type="multipart/form-data",
    )
    assert upload.status_code == 200
    assert upload.get_json()["readiness"]["ready"] is True


def test_workbench_page_and_demo_task(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    page = client.get("/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Customer Data Verification Workbench" in html
    for label in ("Case Ledger", "Document Intake", "Smart Verification", "Manual Review", "Confirm &amp; Write Back"):
        assert label in html
    for label in ("New Task", "New Record Demo", "Update Demo"):
        assert label in html
    assert 'id="verificationPageBottom"' in html
    assert 'id="ledgerPagination"' in html
    assert 'id="saveReviewPageButton"' in html
    assert 'id="demoVariant"' not in html
    assert 'id="archivePreviewButton"' in html
    assert 'accept=".json,.pdf,application/json,application/pdf"' in html
    assert 'data-scenario-example="${example.variant}"' in html
    assert 'variant: "address_conflict"' in html
    assert 'variant: "expired_premises"' in html
    assert 'variant: "quarterly_revenue"' in html
    assert 'variant: "missing_authorization"' in html
    assert "Address Conflict Example" in html
    assert "Expired Premises Example" in html
    assert "Quarterly Revenue Example" in html
    assert "Missing Authorization Example" in html
    assert "Change application - address conflict test" in html
    assert "Premises proof - expired test" in html
    assert "Change application - quarterly revenue test" in html

    created = client.post("/api/demo-task", json={"scenario": "information_update"})
    assert created.status_code == 201
    task = created.get_json()
    assert task["scenario"] == "information_update"
    assert task["archive"]["source_format"] == "pdf"
    assert task["archive"]["archive_version"] == "v7"
    assert task["archive"]["parsed_field_count"] == 20
    assert task["readiness"]["ready"] is True
    preview = client.get(f"/api/tasks/{task['task_id']}/archive/preview")
    assert preview.status_code == 200
    assert preview.get_json()["preview_kind"] == "pdf"


def test_new_record_demo_does_not_require_archive(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    created = client.post("/api/demo-task", json={"scenario": "new_record"})
    assert created.status_code == 201
    task = created.get_json()
    assert task["scenario"] == "new_record"
    assert task["archive"] is None
    assert task["readiness"] == {
        "ready": True,
        "missing_materials": [],
        "archive_required": False,
        "archive_present": False,
    }


def test_demo_task_context_can_be_edited_until_verification(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post("/api/demo-task", json={"scenario": "new_record"}).get_json()

    updated = client.patch(
        f"/api/tasks/{task['task_id']}/context",
        json={
            "customer_name": "修改后的企业名称有限公司",
            "business_type": "补充建档",
            "description": "客户经理修改后的任务说明",
            "authorized_fields": ["company_name", "business_address"],
        },
    )
    assert updated.status_code == 200
    edited = updated.get_json()
    assert edited["customer_name"] == "修改后的企业名称有限公司"
    assert edited["business_type"] == "补充建档"
    assert edited["description"] == "客户经理修改后的任务说明"
    assert edited["authorized_fields"] == ["company_name", "business_address"]

    verified = start_and_verify(client, task["task_id"])
    assert verified["verification"]["report"]["task_type"] == "补充建档"
    blocked = client.patch(
        f"/api/tasks/{task['task_id']}/context",
        json={"customer_name": "核验后修改"},
    )
    assert blocked.status_code == 409


def test_task_ledger_summarizes_tasks_and_resume_stage(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post("/api/demo-task", json={"scenario": "new_record"}).get_json()

    ledger = client.get("/api/tasks")
    assert ledger.status_code == 200
    payload = ledger.get_json()
    assert payload["total"] == 1
    summary = payload["tasks"][0]
    assert summary["task_id"] == task["task_id"]
    assert summary["customer_name"] == "杭州启衡精密机械有限公司"
    assert summary["stage"] == "intake"
    assert summary["material_count"] == 4
    assert summary["materials_complete"] is True
    assert summary["archive_required"] is False
    assert "verification" not in summary

    start_and_verify(client, task["task_id"])
    refreshed = client.get("/api/tasks").get_json()["tasks"][0]
    assert refreshed["stage"] == "review"
    assert refreshed["has_verification"] is True
    assert refreshed["risk_count"] == 0
    assert refreshed["archive_version"] == "new"


def test_demo_materials_use_pdf_and_can_be_previewed(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post("/api/demo-task", json={"scenario": "new_record"}).get_json()

    assert all(
        material["original_name"].endswith(".pdf")
        for material in task["materials"].values()
    )
    preview = client.get(
        f"/api/tasks/{task['task_id']}/materials/business_license/preview"
    )
    assert preview.status_code == 200
    payload = preview.get_json()
    assert payload["preview_kind"] == "pdf"
    assert "企业名称" in payload["text"]

    raw = client.get(
        f"/api/tasks/{task['task_id']}/materials/business_license/file"
    )
    assert raw.status_code == 200
    assert raw.mimetype == "application/pdf"


def test_task_can_be_deleted_from_ledger(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post("/api/demo-task", json={"scenario": "new_record"}).get_json()

    deleted = client.delete(f"/api/tasks/{task['task_id']}")
    assert deleted.status_code == 204
    assert client.get(f"/api/tasks/{task['task_id']}").status_code == 404
    assert client.get("/api/tasks").get_json()["total"] == 0


def test_chinese_pdf_upload_preserves_extension_and_triggers_conflict(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()
    source = (
        Path(__file__).resolve().parents[1]
        / "examples"
        / "C-001"
        / "test_variants"
        / "企业客户资料变更申请书_地址冲突测试.pdf"
    )
    with source.open("rb") as upload:
        replaced = client.post(
            f"/api/tasks/{task['task_id']}/materials/change_application",
            data={"file": (upload, source.name)},
            content_type="multipart/form-data",
        )
    assert replaced.status_code == 200
    material = replaced.get_json()["materials"]["change_application"]
    assert material["stored_path"].endswith(".pdf")

    verified = start_and_verify(client, task["task_id"])
    fields = {
        item["field"]: item
        for item in verified["verification"]["report"]["items"]
    }
    assert fields["business_address"]["status"] == "needs_confirmation"


def test_demo_variant_presets_support_conflict_and_missing_document(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path)
    client = app.test_client()

    conflict_task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update", "variant": "address_conflict"},
    ).get_json()
    assert "地址冲突测试" in conflict_task["materials"]["change_application"][
        "original_name"
    ]
    conflict_result = start_and_verify(client, conflict_task["task_id"])
    conflict_fields = {
        item["field"]: item
        for item in conflict_result["verification"]["report"]["items"]
    }
    assert conflict_fields["business_address"]["status"] == "needs_confirmation"

    missing_task = client.post(
        "/api/demo-task",
        json={
            "scenario": "information_update",
            "variant": "missing_authorization",
        },
    ).get_json()
    assert "authorization_letter" not in missing_task["materials"]
    blocked = client.post(f"/api/tasks/{missing_task['task_id']}/start")
    assert blocked.status_code == 409

    expired_task = client.post(
        "/api/demo-task",
        json={
            "scenario": "information_update",
            "variant": "expired_premises",
        },
    ).get_json()
    expired_result = start_and_verify(client, expired_task["task_id"])
    expired_fields = {
        item["field"]: item
        for item in expired_result["verification"]["report"]["items"]
    }
    assert expired_fields["business_address"]["status"] == "prohibited"

    revenue_task = client.post(
        "/api/demo-task",
        json={
            "scenario": "information_update",
            "variant": "quarterly_revenue",
        },
    ).get_json()
    assert set(revenue_task["authorized_fields"]) == {
        "business_address",
        "revenue",
        "statistical_period",
    }
    revenue_result = start_and_verify(client, revenue_task["task_id"])
    revenue_fields = {
        item["field"]: item
        for item in revenue_result["verification"]["report"]["items"]
    }
    assert revenue_fields["revenue"]["status"] == "needs_evidence"
    assert revenue_fields["statistical_period"]["status"] == "needs_evidence"


def test_example_material_can_be_switched_inside_existing_task(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()

    conflict = client.post(
        f"/api/tasks/{task['task_id']}/materials/change_application/example",
        json={"variant": "address_conflict"},
    )
    assert conflict.status_code == 200
    assert "地址冲突测试" in conflict.get_json()["materials"][
        "change_application"
    ]["original_name"]

    expired = client.post(
        f"/api/tasks/{task['task_id']}/materials/business_premises_proof/example",
        json={"variant": "expired_premises"},
    )
    assert expired.status_code == 200
    assert "已过期测试" in expired.get_json()["materials"][
        "business_premises_proof"
    ]["original_name"]

    revenue = client.post(
        f"/api/tasks/{task['task_id']}/materials/change_application/example",
        json={"variant": "quarterly_revenue"},
    )
    assert revenue.status_code == 200
    revenue_task = revenue.get_json()
    assert "季度收入测试" in revenue_task["materials"]["change_application"][
        "original_name"
    ]
    assert set(revenue_task["authorized_fields"]) == {
        "business_address",
        "revenue",
        "statistical_period",
    }

    missing = client.post(
        f"/api/tasks/{task['task_id']}/materials/authorization_letter/example",
        json={"variant": "missing_authorization"},
    )
    assert missing.status_code == 200
    missing_task = missing.get_json()
    assert "authorization_letter" not in missing_task["materials"]
    assert missing_task["readiness"]["ready"] is False

    for document_type in (
        "authorization_letter",
        "business_premises_proof",
        "change_application",
    ):
        restored = client.post(
            f"/api/tasks/{task['task_id']}/materials/{document_type}/example",
            json={"variant": "normal"},
        )
        assert restored.status_code == 200
        assert restored.get_json()["readiness"]["ready"] is True

    completed = start_and_verify(client, task["task_id"])
    fields = {
        item["field"]: item
        for item in completed["verification"]["report"]["items"]
    }
    assert fields["business_address"]["status"] == "submitable"
    assert fields["revenue"]["status"] == "needs_confirmation"
    assert fields["statistical_period"]["status"] == "submitable"
    finalized = client.post(
        f"/api/tasks/{task['task_id']}/finalize",
        json={
            "fields": ["business_address", "revenue", "statistical_period"],
            "confirmed_by": "测试客户经理",
            "note": "已补充年度收入材料并重新核验",
        },
    )
    assert finalized.status_code == 200
    assert finalized.get_json()["status"] == "simulation_completed"


def test_address_conflict_example_can_complete_final_confirmation(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()
    conflict = client.post(
        f"/api/tasks/{task['task_id']}/materials/change_application/example",
        json={"variant": "address_conflict"},
    )
    assert conflict.status_code == 200
    verified = start_and_verify(client, task["task_id"])
    fields = {
        item["field"]: item
        for item in verified["verification"]["report"]["items"]
    }
    assert fields["business_address"]["status"] == "needs_confirmation"

    reviewed = client.patch(
        f"/api/tasks/{task['task_id']}/fields/business_address",
        json={
            "decision": "modify",
            "value": "杭州市临安区科技大道61号",
            "note": "核对经营场所证明后采用该地址",
        },
    )
    assert reviewed.status_code == 200
    finalized = client.post(
        f"/api/tasks/{task['task_id']}/finalize",
        json={
            "fields": ["business_address"],
            "confirmed_by": "测试客户经理",
            "note": "地址冲突已人工核实",
        },
    )
    assert finalized.status_code == 200
    result = finalized.get_json()
    assert result["status"] == "simulation_completed"
    assert result["final_confirmation"]["fields"][0]["value"] == (
        "杭州市临安区科技大道61号"
    )


def test_archive_pdf_is_parsed_and_previewable(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()
    source = (
        Path(__file__).resolve().parents[1]
        / "examples"
        / "C-001"
        / "demo_materials"
        / "存量客户档案_杭州启衡_v7.pdf"
    )
    with source.open("rb") as upload:
        response = client.post(
            f"/api/tasks/{task['task_id']}/archive",
            data={"file": (upload, source.name)},
            content_type="multipart/form-data",
        )
    assert response.status_code == 200
    archive = response.get_json()["archive"]
    assert archive["source_format"] == "pdf"
    assert archive["archive_version"] == "v7"
    assert archive["parsed_field_count"] == 20

    preview = client.get(f"/api/tasks/{task['task_id']}/archive/preview")
    assert preview.status_code == 200
    assert preview.get_json()["preview_kind"] == "pdf"
    assert "经营地址" in preview.get_json()["text"]

    completed = start_and_verify(client, task["task_id"])
    fields = {
        item["field"]: item
        for item in completed["verification"]["report"]["items"]
    }
    assert fields["business_address"]["archive_value"] == "杭州市临安区青山路19号"


def test_material_upload_rejects_unsupported_extension(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = create_test_task(client, "new_record").get_json()
    response = client.post(
        f"/api/tasks/{task['task_id']}/materials/business_license",
        data={"file": (io.BytesIO(b"executable"), "material.exe")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert "不支持" in response.get_json()["error"]


def start_and_verify(client, task_id: str):
    started = client.post(f"/api/tasks/{task_id}/start")
    assert started.status_code == 200
    verified = client.post(
        f"/api/tasks/{task_id}/verify",
        json={"mode": "offline"},
    )
    assert verified.status_code == 200
    return verified.get_json()


def test_new_record_verification_returns_all_fields(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post("/api/demo-task", json={"scenario": "new_record"}).get_json()

    completed = start_and_verify(client, task["task_id"])

    assert completed["status"] == "verification_completed"
    assert completed["verification"]["mode"] == "offline"
    assert completed["verification"]["report"]["summary"]["total"] == 20
    assert len(completed["verification"]["report"]["items"]) == 20
    fields = {
        item["field"]: item
        for item in completed["verification"]["report"]["items"]
    }
    assert fields["archive_version"]["system_managed"] is True
    assert not any(
        finding["rule_id"] == "R007_ARCHIVE_CONFLICT"
        for finding in completed["verification"]["report"]["rule_findings"]
    )
    assert completed["verification"]["report"]["summary"]["submitable"] == 20
    assert all(
        item["scope_authorized"]
        for item in completed["verification"]["report"]["items"]
    )


def test_update_verification_compares_old_and_new_values(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()

    completed = start_and_verify(client, task["task_id"])
    fields = {
        item["field"]: item
        for item in completed["verification"]["report"]["items"]
    }

    assert fields["business_address"]["archive_value"] == "杭州市临安区青山路19号"
    assert fields["business_address"]["proposed_value"] == "杭州市临安区科技大道61号"
    assert fields["business_address"]["scope_authorized"] is True
    assert "既有档案不同" in fields["business_address"]["reason"]
    assert fields["bank_account"]["scope_authorized"] is False


def test_field_review_requires_note_and_preserves_scope(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()
    completed = start_and_verify(client, task["task_id"])
    task_id = completed["task_id"]

    missing_note = client.patch(
        f"/api/tasks/{task_id}/fields/business_address",
        json={"decision": "modify", "value": "杭州市测试地址"},
    )
    assert missing_note.status_code == 422

    reviewed = client.patch(
        f"/api/tasks/{task_id}/fields/business_address",
        json={
            "decision": "modify",
            "value": "杭州市测试地址",
            "note": "按变更申请书人工复核",
        },
    )
    assert reviewed.status_code == 200
    review = reviewed.get_json()["verification"]["field_reviews"]["business_address"]
    assert review["status"] == "needs_confirmation"
    assert review["modified"] is True

    out_of_scope = client.patch(
        f"/api/tasks/{task_id}/fields/bank_account",
        json={
            "decision": "modify",
            "value": "9999999999999999",
            "note": "越权修改",
        },
    )
    assert out_of_scope.status_code == 422
    assert "授权" in out_of_scope.get_json()["error"]


def test_replacing_material_invalidates_completed_verification(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()
    completed = start_and_verify(client, task["task_id"])
    assert completed["status"] == "verification_completed"

    replaced = client.post(
        f"/api/tasks/{task['task_id']}/materials/business_license",
        data={"file": (io.BytesIO(b"replacement"), "replacement.txt")},
        content_type="multipart/form-data",
    )
    assert replaced.status_code == 200
    updated = replaced.get_json()
    assert updated["status"] == "draft"
    assert "verification" not in updated
    assert any(
        event["event"] == "verification_invalidated"
        for event in updated["audit"][-2:]
    )


def test_finalize_update_simulates_commit_and_readback(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()
    completed = start_and_verify(client, task["task_id"])

    finalized = client.post(
        f"/api/tasks/{task['task_id']}/finalize",
        json={
            "fields": ["business_address"],
            "confirmed_by": "测试客户经理",
            "note": "已核对经营场所证明与变更申请书",
        },
    )

    assert finalized.status_code == 200
    result = finalized.get_json()
    assert result["status"] == "simulation_completed"
    confirmation = result["final_confirmation"]
    assert confirmation["audit"]["status"] == "readback_verified"
    assert confirmation["audit"]["previous_version"] == "v7"
    assert confirmation["audit"]["committed_version"] == "v8"
    assert confirmation["audit"]["updated_fields"] == ["business_address"]
    assert confirmation["audit"]["readback_verified"] is True
    assert confirmation["direct_write_allowed"] is False

    original_archive = json.loads(
        (tmp_path / task["task_id"] / "archive.json").read_text(encoding="utf-8")
    )
    assert original_archive["archive_version"] == "v7"
    simulated_archive = json.loads(
        (
            tmp_path
            / task["task_id"]
            / confirmation["commit_path"]
            / "archive_after.json"
        ).read_text(encoding="utf-8")
    )
    assert simulated_archive["archive_version"] == "v8"
    assert (
        simulated_archive["values"]["business_address"]
        == "杭州市临安区科技大道61号"
    )

    duplicate = client.post(
        f"/api/tasks/{task['task_id']}/finalize",
        json={
            "fields": ["business_address"],
            "confirmed_by": "测试客户经理",
            "note": "重复提交",
        },
    )
    assert duplicate.status_code == 200
    assert (
        duplicate.get_json()["final_confirmation"]["audit"]["idempotency_key"]
        == confirmation["audit"]["idempotency_key"]
    )
    locked_review = client.patch(
        f"/api/tasks/{task['task_id']}/fields/business_address",
        json={"decision": "accept", "value": "杭州市临安区科技大道61号"},
    )
    assert locked_review.status_code == 422


def test_finalize_blocks_unauthorized_and_needs_evidence_fields(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    update_task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()
    start_and_verify(client, update_task["task_id"])

    unauthorized = client.post(
        f"/api/tasks/{update_task['task_id']}/finalize",
        json={
            "fields": ["bank_account"],
            "confirmed_by": "测试客户经理",
            "note": "越权尝试",
        },
    )
    assert unauthorized.status_code == 422
    assert "授权" in unauthorized.get_json()["error"]

    reviewed = client.patch(
        f"/api/tasks/{update_task['task_id']}/fields/business_address",
        json={
            "decision": "need_evidence",
            "value": "杭州市临安区科技大道61号",
            "note": "地址证明仍需补充",
        },
    )
    assert reviewed.status_code == 200
    blocked = client.post(
        f"/api/tasks/{update_task['task_id']}/finalize",
        json={
            "fields": ["business_address"],
            "confirmed_by": "测试客户经理",
            "note": "补证未完成时尝试提交",
        },
    )
    assert blocked.status_code == 422
    assert "不能最终确认" in blocked.get_json()["error"]


def test_modified_review_value_can_be_finalized_after_explicit_confirmation(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "information_update"},
    ).get_json()
    start_and_verify(client, task["task_id"])
    reviewed = client.patch(
        f"/api/tasks/{task['task_id']}/fields/business_address",
        json={
            "decision": "modify",
            "value": "杭州市临安区科技大道88号",
            "note": "客户经理按纸质材料人工更正",
        },
    )
    assert reviewed.status_code == 200

    finalized = client.post(
        f"/api/tasks/{task['task_id']}/finalize",
        json={
            "fields": ["business_address"],
            "confirmed_by": "测试客户经理",
            "note": "已再次核对纸质材料并批准",
        },
    )
    assert finalized.status_code == 200
    result = finalized.get_json()
    assert result["status"] == "simulation_completed"
    assert (
        result["final_confirmation"]["fields"][0]["value"]
        == "杭州市临安区科技大道88号"
    )


def test_new_record_can_create_first_simulated_archive(tmp_path: Path) -> None:
    app = create_app(tmp_path)
    client = app.test_client()
    task = client.post(
        "/api/demo-task",
        json={"scenario": "new_record"},
    ).get_json()
    verified = start_and_verify(client, task["task_id"])
    business_fields = [
        item["field"]
        for item in verified["verification"]["report"]["items"]
        if item["scope_authorized"]
        and not item["system_managed"]
        and item["status"] == "submitable"
    ]
    assert len(business_fields) == 19

    blocked = client.post(
        f"/api/tasks/{task['task_id']}/finalize",
        json={
            "fields": ["archive_version"],
            "confirmed_by": "测试客户经理",
            "note": "尝试人工确认系统字段",
        },
    )
    assert blocked.status_code == 422
    assert "系统维护字段" in blocked.get_json()["error"]

    finalized = client.post(
        f"/api/tasks/{task['task_id']}/finalize",
        json={
            "fields": business_fields,
            "confirmed_by": "测试客户经理",
            "note": "首次建档字段已逐项核对",
        },
    )
    assert finalized.status_code == 200
    result = finalized.get_json()
    audit = result["final_confirmation"]["audit"]
    assert result["status"] == "simulation_completed"
    assert audit["status"] == "readback_verified"
    assert audit["previous_version"] == "new"
    assert audit["committed_version"] == "v1"
    assert set(audit["updated_fields"]) == set(business_fields)
