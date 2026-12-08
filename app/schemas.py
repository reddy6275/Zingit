"""Pydantic v2 validation schemas for FINDINGIT ai."""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

ALLOWED_CATEGORIES = [
    "Electronics",
    "ID & Cards",
    "Wallets & Bags",
    "Books & Notes",
    "Keys & Accessories",
    "Clothing",
    "Other",
]

SAFE_CAMPUS_LOCATIONS = [
    "Main Library Atrium Help Desk",
    "Student Union Reception",
    "Engineering Quad Security Booth",
    "Science Block Front Desk",
    "Campus Central Lost & Found Office",
    "Sports Complex Reception",
]

REPORT_STATUSES = [
    "open",
    "matched",
    "verification_pending",
    "recovery_in_progress",
    "recovered",
    "closed",
]

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_str(value: Optional[str], max_len: int = 500) -> str:
    if not value:
        return ""
    cleaned = _CONTROL_RE.sub("", str(value)).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:max_len]


class ReportCreateInput(BaseModel):
    report_type: Literal["lost", "found"]
    item_name: str = Field(..., min_length=2, max_length=120)
    category: str = Field(..., min_length=2, max_length=60)
    brand: str = Field(default="unknown", max_length=80)
    color: str = Field(default="unknown", max_length=60)
    material: str = Field(default="unknown", max_length=60)
    shape: str = Field(default="unknown", max_length=60)
    description: str = Field(..., min_length=8, max_length=1500)
    location: str = Field(..., min_length=2, max_length=160)
    event_date: str = Field(..., min_length=8, max_length=20)
    event_time: str = Field(default="", max_length=20)
    private_details: str = Field(default="", max_length=800)
    private_question_hint: str = Field(default="", max_length=200)
    image_hash: str = Field(default="", max_length=128)
    ai_features: list[str] = Field(default_factory=list, max_length=20)
    ai_analyzed: bool = False

    @field_validator(
        "item_name",
        "brand",
        "color",
        "material",
        "shape",
        "description",
        "location",
        "event_date",
        "event_time",
        "private_details",
        "private_question_hint",
        mode="before",
    )
    @classmethod
    def sanitize_strings(cls, v):
        return _clean_str(v, 1500)

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        cleaned = _clean_str(v, 60)
        for cat in ALLOWED_CATEGORIES:
            if cat.lower() == cleaned.lower():
                return cat
        return "Other"

    @field_validator("event_date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            raise ValueError("Date must be in YYYY-MM-DD format.")
        return v

    @field_validator("ai_features", mode="before")
    @classmethod
    def clean_features(cls, v):
        if not v:
            return []
        return [_clean_str(item, 80) for item in list(v)[:15] if _clean_str(item, 80)]


class ReportUpdateInput(BaseModel):
    item_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    category: Optional[str] = Field(default=None, min_length=2, max_length=60)
    brand: Optional[str] = Field(default=None, max_length=80)
    color: Optional[str] = Field(default=None, max_length=60)
    description: Optional[str] = Field(default=None, min_length=8, max_length=1500)
    location: Optional[str] = Field(default=None, min_length=2, max_length=160)
    event_date: Optional[str] = Field(default=None, min_length=8, max_length=20)
    event_time: Optional[str] = Field(default=None, max_length=20)

    @field_validator("*", mode="before")
    @classmethod
    def clean_optional(cls, v):
        if v is None:
            return None
        return _clean_str(v, 1500)


class VisionResponseSchema(BaseModel):
    """Strict no-default schema passed to Gemini response_schema."""

    item_name: str
    category: str
    color: str
    brand: str
    material: str
    shape: str
    visible_features: list[str]
    description: str
    contains_sensitive_document: bool
    confidence_note: str


class VisionExtractionResult(BaseModel):
    item_name: str = Field(default="unknown", max_length=120)
    category: str = Field(default="Other", max_length=60)
    color: str = Field(default="unknown", max_length=60)
    brand: str = Field(default="unknown", max_length=80)
    material: str = Field(default="unknown", max_length=80)
    shape: str = Field(default="unknown", max_length=80)
    visible_features: list[str] = Field(default_factory=list, max_length=12)
    description: str = Field(default="", max_length=800)
    contains_sensitive_document: bool = False
    confidence_note: str = Field(default="", max_length=200)

    @field_validator("category")
    @classmethod
    def normalize_category(cls, v: str) -> str:
        cleaned = _clean_str(v, 60)
        for cat in ALLOWED_CATEGORIES:
            if cat.lower() == cleaned.lower():
                return cat
        return "Other"


class DetectiveResponseSchema(BaseModel):
    """Strict no-default schema passed to Gemini response_schema."""

    description_similarity: float
    visual_similarity: float
    matching_evidence: list[str]
    contradictory_evidence: list[str]
    missing_evidence: list[str]
    explanation: str


class DetectiveMatchEvaluation(BaseModel):
    description_similarity: float = Field(default=0.0, ge=0.0, le=1.0)
    visual_similarity: float = Field(default=0.0, ge=0.0, le=1.0)
    matching_evidence: list[str] = Field(default_factory=list, max_length=8)
    contradictory_evidence: list[str] = Field(default_factory=list, max_length=8)
    missing_evidence: list[str] = Field(default_factory=list, max_length=8)
    explanation: str = Field(default="", max_length=600)


class VerificationAnswerInput(BaseModel):
    answer: str = Field(..., min_length=1, max_length=300)

    @field_validator("answer", mode="before")
    @classmethod
    def clean_answer(cls, v):
        cleaned = _clean_str(v, 300)
        if not cleaned:
            raise ValueError("Answer cannot be empty.")
        return cleaned


class FinderDecisionInput(BaseModel):
    decision: Literal["approve", "reject"]
    note: str = Field(default="", max_length=300)

    @field_validator("note", mode="before")
    @classmethod
    def clean_note(cls, v):
        return _clean_str(v, 300)


class PickupProposalInput(BaseModel):
    pickup_location: str = Field(..., min_length=3, max_length=160)
    pickup_date: str = Field(..., min_length=8, max_length=20)
    pickup_time: str = Field(..., min_length=3, max_length=20)
    notes: str = Field(default="", max_length=300)

    @field_validator("pickup_location", "pickup_date", "pickup_time", "notes", mode="before")
    @classmethod
    def clean_fields(cls, v):
        return _clean_str(v, 300)

    @field_validator("pickup_date")
    @classmethod
    def check_date(cls, v: str) -> str:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            raise ValueError("Pickup date must be YYYY-MM-DD.")
        return v
