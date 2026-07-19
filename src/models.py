"""Domain models for the AutoApply Engine."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Mapping
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, computed_field, field_validator, model_validator


def utc_now() -> datetime:
    """Return the current UTC datetime."""
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class ApplicationStatus(str, Enum):
    """Possible application outcomes."""

    APPLIED = "APPLIED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class FormPlatform(str, Enum):
    """Known application form platforms."""

    GREENHOUSE = "GREENHOUSE"
    LEVER = "LEVER"
    WORKDAY = "WORKDAY"
    LINKEDIN = "LINKEDIN"
    UNKNOWN = "UNKNOWN"


class EmailClassification(str, Enum):
    """Supported inbound email classifications."""

    INTERVIEW_REQUEST = "INTERVIEW_REQUEST"
    REJECTION = "REJECTION"
    FOLLOW_UP = "FOLLOW_UP"
    SPAM = "SPAM"
    UNKNOWN = "UNKNOWN"


class NotificationEventType(str, Enum):
    """Events that can be sent to Discord."""

    APPLIED = "APPLIED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    INTERVIEW = "INTERVIEW"
    FOLLOW_UP_SENT = "FOLLOW_UP_SENT"
    GHOST = "GHOST"


class JobListing(BaseModel):
    """A job discovered from a job board."""

    model_config = ConfigDict(str_strip_whitespace=True)

    id: UUID = Field(default_factory=uuid4)
    title: str
    company: str
    description: str
    apply_url: HttpUrl
    source_board: str
    scraped_at: datetime = Field(default_factory=utc_now)
    raw_html: str | None = None
    url_hash: str = ""

    @field_validator("scraped_at")
    @classmethod
    def normalize_scraped_at(cls, value: datetime) -> datetime:
        """Normalize scraped timestamps to UTC."""
        return ensure_utc(value)

    @model_validator(mode="after")
    def set_url_hash(self) -> "JobListing":
        """Set the SHA256 deduplication hash for the application URL."""
        clean_url = str(self.apply_url).rstrip("/")
        self.url_hash = hashlib.sha256(clean_url.encode("utf-8")).hexdigest()
        return self


class EvaluationResult(BaseModel):
    """LLM evaluation of a job against the user profile."""

    model_config = ConfigDict(str_strip_whitespace=True)

    job_id: UUID
    match_score: int = Field(ge=0, le=100)
    reasoning: str
    ats_resume_summary: str
    evaluated_at: datetime = Field(default_factory=utc_now)

    @computed_field
    @property
    def is_qualified(self) -> bool:
        """Return whether the match score reaches the application threshold."""
        return self.match_score >= 80

    @field_validator("evaluated_at")
    @classmethod
    def normalize_evaluated_at(cls, value: datetime) -> datetime:
        """Normalize evaluation timestamps to UTC."""
        return ensure_utc(value)


class ApplicationResult(BaseModel):
    """Result of an application attempt."""

    model_config = ConfigDict(str_strip_whitespace=True)

    job_id: UUID
    status: ApplicationStatus
    form_platform: FormPlatform = FormPlatform.UNKNOWN
    applied_at: datetime | None = None
    failure_reason: str | None = None

    @model_validator(mode="after")
    def set_applied_timestamp(self) -> "ApplicationResult":
        """Set applied_at automatically when the application succeeds."""
        if self.status == ApplicationStatus.APPLIED and self.applied_at is None:
            self.applied_at = utc_now()
        if self.applied_at is not None:
            self.applied_at = ensure_utc(self.applied_at)
        return self


class EmailSignal(BaseModel):
    """A parsed email signal related to an application."""

    model_config = ConfigDict(str_strip_whitespace=True)

    job_id: UUID | None = None
    sender: str
    subject: str
    body: str
    classification: EmailClassification = EmailClassification.UNKNOWN
    received_at: datetime = Field(default_factory=utc_now)

    @field_validator("received_at")
    @classmethod
    def normalize_received_at(cls, value: datetime) -> datetime:
        """Normalize inbound email timestamps to UTC."""
        return ensure_utc(value)


class UserProfile(BaseModel):
    """Validated candidate profile used for scoring and form answers."""

    model_config = ConfigDict(str_strip_whitespace=True)

    full_name: str
    current_role: str
    email: str
    phone: str = ""
    location: str
    years_experience: float = Field(ge=0)
    education: str
    skills: list[str]
    key_projects: list[str]
    target_roles: list[str]
    target_locations: list[str]
    min_salary_usd: int = Field(ge=0)
    min_match_score: int = Field(default=80, ge=0, le=100)
    notice_period: str
    visa_sponsorship_needed: bool
    willing_to_relocate: bool
    blacklisted_companies: list[str] = Field(default_factory=list)
    resume_path: Path
    salary_expectation_usd: str
    custom_answers: Mapping[str, str] = Field(default_factory=dict)

    @field_validator("resume_path")
    @classmethod
    def validate_resume_path(cls, value: Path) -> Path:
        """Ensure the configured resume file exists."""
        if not value.exists():
            raise ValueError(f"Resume file does not exist: {value}")
        return value


__all__ = [
    "ApplicationResult",
    "ApplicationStatus",
    "EmailClassification",
    "EmailSignal",
    "EvaluationResult",
    "FormPlatform",
    "JobListing",
    "NotificationEventType",
    "UserProfile",
    "ensure_utc",
    "utc_now",
]
