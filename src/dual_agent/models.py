from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FieldKey(StrEnum):
    COMPANY_NAME = "company_name"
    UNIFIED_SOCIAL_CREDIT_CODE = "unified_social_credit_code"
    REGISTERED_ADDRESS = "registered_address"
    BUSINESS_ADDRESS = "business_address"
    LEGAL_REPRESENTATIVE = "legal_representative"
    ID_NUMBER = "id_number"
    CONTACT_PERSON = "contact_person"
    CONTACT_PHONE = "contact_phone"
    ESTABLISHMENT_DATE = "establishment_date"
    BUSINESS_SCOPE = "business_scope"
    REGISTERED_CAPITAL = "registered_capital"
    INDUSTRY = "industry"
    REVENUE = "revenue"
    STATISTICAL_PERIOD = "statistical_period"
    CURRENCY = "currency"
    AMOUNT_UNIT = "amount_unit"
    BANK_NAME = "bank_name"
    BANK_ACCOUNT = "bank_account"
    MATERIAL_DATE = "material_date"
    ARCHIVE_VERSION = "archive_version"


FIELD_LABELS: dict[str, str] = {
    FieldKey.COMPANY_NAME: "企业名称",
    FieldKey.UNIFIED_SOCIAL_CREDIT_CODE: "统一社会信用代码",
    FieldKey.REGISTERED_ADDRESS: "注册地址",
    FieldKey.BUSINESS_ADDRESS: "经营地址",
    FieldKey.LEGAL_REPRESENTATIVE: "法定代表人",
    FieldKey.ID_NUMBER: "证件号码",
    FieldKey.CONTACT_PERSON: "联系人",
    FieldKey.CONTACT_PHONE: "联系电话",
    FieldKey.ESTABLISHMENT_DATE: "成立日期",
    FieldKey.BUSINESS_SCOPE: "经营范围",
    FieldKey.REGISTERED_CAPITAL: "注册资本",
    FieldKey.INDUSTRY: "所属行业",
    FieldKey.REVENUE: "营业收入",
    FieldKey.STATISTICAL_PERIOD: "统计期间",
    FieldKey.CURRENCY: "币种",
    FieldKey.AMOUNT_UNIT: "金额单位",
    FieldKey.BANK_NAME: "开户行",
    FieldKey.BANK_ACCOUNT: "账号",
    FieldKey.MATERIAL_DATE: "材料日期",
    FieldKey.ARCHIVE_VERSION: "档案版本",
}

FIELD_ORDER: list[str] = [str(field) for field in FieldKey]


class DocumentType(StrEnum):
    BUSINESS_LICENSE = "business_license"
    BUSINESS_PREMISES_PROOF = "business_premises_proof"
    CHANGE_APPLICATION = "change_application"
    AUTHORIZATION_LETTER = "authorization_letter"


DOCUMENT_LABELS: dict[str, str] = {
    DocumentType.BUSINESS_LICENSE: "营业执照",
    DocumentType.BUSINESS_PREMISES_PROOF: "经营场所证明",
    DocumentType.CHANGE_APPLICATION: "变更申请书",
    DocumentType.AUTHORIZATION_LETTER: "授权委托书",
}


class VerificationStatus(StrEnum):
    SUBMITABLE = "submitable"
    NEEDS_CONFIRMATION = "needs_confirmation"
    NEEDS_EVIDENCE = "needs_evidence"
    PROHIBITED = "prohibited"


STATUS_LABELS: dict[str, str] = {
    VerificationStatus.SUBMITABLE: "可提交",
    VerificationStatus.NEEDS_CONFIRMATION: "需确认",
    VerificationStatus.NEEDS_EVIDENCE: "需补证",
    VerificationStatus.PROHIBITED: "禁止写入",
}


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class Material(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    document_type: DocumentType
    title: str
    path: str
    document_date: date | None = None
    valid_until: date | None = None


class CaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    task_type: str
    description: str
    as_of_date: date
    scenario: str
    materials: list[Material]
    archive_path: str


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="ignore")

    document_id: str
    page: int | None = None
    quote: str = ""

    @field_validator("page")
    @classmethod
    def page_must_be_positive(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError("page must be at least 1")
        return value


class CandidateEvidence(BaseModel):
    model_config = ConfigDict(extra="ignore")

    value: Any = None
    source: SourceReference


class ExtractedField(BaseModel):
    model_config = ConfigDict(extra="ignore")

    value: Any = None
    source: SourceReference | None = None
    candidates: list[CandidateEvidence] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: str = ""


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    case_id: str
    fields: dict[str, ExtractedField]


class RuleFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    field: str | None = None
    document_id: str | None = None
    severity: Severity
    message: str


class ModelVerificationItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    field: str
    status: VerificationStatus
    reason: str
    suggested_value: Any = None
    action: str = ""
    source: SourceReference | None = None
    source_verified: bool = False


class VerificationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    label: str
    proposed_value: Any = None
    archive_value: Any = None
    source: SourceReference | None = None
    status: VerificationStatus
    reason: str
    suggested_value: Any = None
    action: str = ""
    rule_ids: list[str] = Field(default_factory=list)
    independent_source_verified: bool = False


class VerificationSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    submitable: int = 0
    needs_confirmation: int = 0
    needs_evidence: int = 0
    prohibited: int = 0
    total: int = 0
    overall_action: str = ""


class RoutingReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    field: str | None = None
    message: str


class RoutingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy_version: str
    triggered: bool
    risk_level: str
    reasons: list[RoutingReason] = Field(default_factory=list)
    verification_agent_used: bool = False
    note: str = ""


class CaseReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    task_type: str
    generated_at: datetime
    model: str
    mode: str
    routing: RoutingDecision | None = None
    summary: VerificationSummary
    items: list[VerificationItem]
    rule_findings: list[RuleFinding]
    runtime_seconds: float
    estimated_cost_cny: float


class ChangeEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    label: str
    old_value: Any = None
    proposed_value: Any = None
    operation: str
    status: VerificationStatus
    reason: str
    source: SourceReference | None = None


class ChangeSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    generated_at: datetime
    export_mode: str = "simulation_only"
    direct_write_allowed: bool = False
    note: str = "仅用于模拟核验，不连接或直接修改任何真实银行系统。"
    changes: list[ChangeEntry]


class ConfirmedChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    value: Any
    source: SourceReference | None = None


class ConfirmationPack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    case_id: str
    run_id: str
    archive_version: str
    confirmed_by: str
    confirmed_at: datetime
    fields: list[ConfirmedChange]


class SimulationAudit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    commit_id: str
    idempotency_key: str
    case_id: str
    run_id: str
    confirmed_by: str
    previous_version: str
    committed_version: str | None
    updated_fields: list[str]
    skipped_fields: list[str]
    before_sha256: str
    after_sha256: str | None
    readback_verified: bool
    direct_write_allowed: bool = False
    note: str


class LLMCallRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimate_cost_cny: float
    started_at: datetime
    elapsed_seconds: float
