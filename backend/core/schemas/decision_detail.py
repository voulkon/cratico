"""
Pydantic schemas for the decision detail endpoint.

These models mirror the dict structure returned by
``api.views.decisions.details.decision_detail`` so the view can use
``api.utils.response.pydantic_response`` instead of returning a plain dict.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from pydantic import BaseModel

# ── Nested models ──────────────────────────────────────────────


class OrganizationInfo(BaseModel):
    uid: str
    label: str
    latin_name: Optional[str] = None
    category: Optional[str] = None


class DecisionTypeInfo(BaseModel):
    uid: str
    label: str


class SignerInfo(BaseModel):
    uid: str
    first_name: str
    last_name: str
    active: bool = True
    has_organization_sign_rights: bool = False


class UnitInfo(BaseModel):
    uid: str
    label: str
    active: bool = True
    category: Optional[str] = None


class AttachmentInfo(BaseModel):
    attachment_id: str
    filename: str
    mime_type: Optional[str] = None
    description: Optional[str] = None
    checksum: Optional[str] = None


class AIAnalysisInfo(BaseModel):
    status: Optional[str] = None
    summary: Optional[str] = None
    cost_usd: Optional[str] = None
    model_used: Optional[str] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None


class CounterpartCandidate(BaseModel):
    """One scored AFM candidate from a counterpart-recovery attempt."""

    afm: str
    score: Optional[float] = None
    signals: list[str] = []
    name: Optional[str] = None
    entity_type: Optional[str] = None
    total_appearances: Optional[int] = None
    exists_in_db: bool = False


class CounterpartRecoveryInfo(BaseModel):
    """Latest counterpart-recovery attempt for the decision."""

    id: int
    status: str
    method: Optional[str] = None
    recovered_afm: Optional[str] = None
    recovered_name: Optional[str] = None
    original_afm: Optional[str] = None
    confidence: Optional[float] = None
    evidence: Optional[str] = None
    extraction_provider: Optional[str] = None
    recovered_at: Optional[datetime] = None
    candidates: list[CounterpartCandidate] = []
    ambiguous: bool = False


class OneLinerAttemptInfo(BaseModel):
    """One stored one-liner generation attempt (attempts history)."""

    id: int
    attempt: int
    status: Optional[str] = None
    one_liner: Optional[str] = None
    model: Optional[str] = None
    prompt_kind: Optional[str] = None
    extraction_provider: Optional[str] = None
    extraction_id: Optional[int] = None
    cost_usd: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    error_message: Optional[str] = None
    completed_at: Optional[datetime] = None


# ── Top-level response ─────────────────────────────────────────


class DecisionDetailResponse(BaseModel):
    id: int
    ada: Optional[str] = None
    version_id: Optional[str] = None
    corrected_version_id: Optional[str] = None
    protocol_number: Optional[str] = None
    subject: Optional[str] = None
    amount: Optional[float] = None
    currency: Optional[str] = None
    financial_year: Optional[int] = None
    issue_date: Optional[date] = None
    publish_timestamp: Optional[datetime] = None
    submission_timestamp: Optional[datetime] = None
    status: Optional[str] = None
    document_url: Optional[str] = None
    document_checksum: Optional[str] = None
    url: Optional[str] = None
    diavgeia_page_url: Optional[str] = None
    diavgeia_doc_url: Optional[str] = None
    has_document_content: bool = False
    ai_analyses: list[AIAnalysisInfo] = []
    # Per-decision one-liner attempts (newest first) + the display default
    one_liners: list[OneLinerAttemptInfo] = []
    default_one_liner: Optional[OneLinerAttemptInfo] = None
    warnings: Optional[list] = None
    has_private_data: bool = False
    organization: Optional[OrganizationInfo] = None
    decision_type: Optional[DecisionTypeInfo] = None
    signers: list[SignerInfo] = []
    units: list[UnitInfo] = []
    attachments: list[AttachmentInfo] = []
    thematic_category_ids: Optional[list] = None
    # Amount correction state (for the "verify amount" UI knob)
    has_corrected_amounts: bool = False
    corrected_amount: Optional[float] = None
    # Non-monetary amount state — the recorded amount is a counterpart AFM
    # (ΑΦΜ) or a budget KAE (ΚΑΕ), not money.  The real amount is unknown, so
    # the value must not be presented as a monetary amount.
    has_invalid_amount: bool = False
    invalid_amount_reason: Optional[str] = None
    invalid_amount_value: Optional[str] = None
    # The raw value Diavgeia recorded in the amount field (for the UI to show
    # what was written, even though it is excluded from every total).
    recorded_amount: Optional[float] = None
    # Decision-level counterpart issue: a counterpart AFM equals the issuing
    # organization's own VAT number.  The amounts are believed — only the
    # counterpart is unknown (recovered in a future pass).
    has_self_counterpart: bool = False
    self_counterpart_afm: Optional[str] = None
    # Counterpart recovery (newest APPLIED / NEEDS_REVIEW attempt).
    counterpart_recovery: Optional[CounterpartRecoveryInfo] = None
