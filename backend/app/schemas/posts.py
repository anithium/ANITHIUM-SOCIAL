from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PostCreateRequest(BaseModel):
    caption: str = Field(default="", max_length=20_000)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            ZoneInfo(cleaned)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("A valid IANA timezone is required") from exc
        return cleaned


class PostUpdateRequest(BaseModel):
    caption: str = Field(max_length=20_000)


class PostTargetResponse(BaseModel):
    social_account_id: UUID
    platform: str
    account_name: str


class PostResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    created_by: UUID
    caption: str
    status: str
    scheduled_at: datetime | None
    timezone: str
    published_at: datetime | None
    approval_status: str = "not_required"
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    review_comment: str | None = None
    targets: list[PostTargetResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
