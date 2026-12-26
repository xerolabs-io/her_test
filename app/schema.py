from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, field_validator, Field, HttpUrl
from app.core import parse_public_key
from typing import Any

class mailCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip().lower()
            if len(cleaned) > 255:
                raise ValueError("Email address too long")
            return cleaned
        return value

class mailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    created_at: datetime
    message: str

class authRequest(BaseModel):
    id_token: str
    public_key: str = Field(min_length=20, max_length=512)

    @field_validator("public_key")
    @classmethod
    def validate_public_key(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            parse_public_key(cleaned)
        except Exception:
            raise ValueError("Invalid Public Key Format.")
        return cleaned

class profileLinkList(BaseModel):
    name:str
    link: str

class userProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str | None = None
    email: str
    student_id: str
    branch: str | None = None
    desc: str | None = None
    profile_link: list[profileLinkList] | None = None
    tags: list[str] | None = None
    verticals: list[str] | None = None
    created_at: datetime
    message: str | None = None

class loginResponse(BaseModel):
    access_token: str
    expires_in: int
    user: userProfile

class tagResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str

class verticalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    gradient: str
    icon_name: str
    lead: str
    lead_profile: str | None = None
    description: str | None = None
    tags: list[tagResponse] = []

class blogAuthor(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str | None = None
    student_id: str | None = None

class blogCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=250)
    article: str = Field(min_length=10)
    images: list[HttpUrl] | None = Field(default=None, max_length=10)
    tags: list[str] = Field(min_length=1, max_length=10)

    @field_validator("title", "article")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty or whitespace")
        return cleaned

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        seen: set[str] = set()
        cleaned_tags: list[str] = []
        for tag in values:
            t = tag.strip()
            key = t.lower()
            if t and key not in seen:
                seen.add(key)
                cleaned_tags.append(t)
        if not cleaned_tags:
            raise ValueError("At least one valid tag is required")
        return cleaned_tags

class blogDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    article: str
    images: list[str] | None = None
    tags: list[tagResponse]
    author: blogAuthor
    created_at: datetime

class blogSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    image: str | None = None
    tags: list[str] = []
    author: blogAuthor
    created_at: datetime

class paginatedBlogResponse(BaseModel):
    items: list[blogSummaryResponse]
    total: int
    page: int
    limit: int
    total_pages: int
    has_next: bool

class verticalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=100)
    gradient: str = Field(min_length=2, max_length=255)
    icon_name: str = Field(min_length=1, max_length=100)
    lead: str = Field(min_length=2, max_length=100)
    lead_profile: HttpUrl | None = None
    description: str = Field(min_length=10, max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("name", "gradient", "icon_name", "lead", "description")
    @classmethod
    def strip_required_fields(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty or whitespace")
        return cleaned

    @field_validator("lead_profile")
    @classmethod
    def validate_lead_profile_len(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is not None and len(str(value)) > 500:
            raise ValueError("Lead profile URL must be at most 500 characters")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        seen: set[str] = set()
        cleaned_tags: list[str] = []
        for tag in values:
            t = tag.strip()
            if len(t) > 64:
                raise ValueError(f"Tag '{t}' exceeds 64 characters")
            key = t.lower()
            if t and key not in seen:
                seen.add(key)
                cleaned_tags.append(t)
        return cleaned_tags

class announcementCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=250)
    desc: str = Field(min_length=5, max_length=5000)
    date: datetime | None = None
    link: HttpUrl | None = None

    @field_validator("title", "desc")
    @classmethod
    def strip_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty or whitespace")
        return cleaned

    @field_validator("link")
    @classmethod
    def validate_link_len(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is not None and len(str(value)) > 500:
            raise ValueError("Link must be at most 500 characters")
        return value


class announcementResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    desc: str
    date: datetime
    link: str | None = None

class tagCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=64)
    vertical_ids: list[int] = Field(default_factory=list, max_length=20)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Tag name cannot be empty or whitespace")
        return cleaned

    @field_validator("vertical_ids")
    @classmethod
    def validate_vertical_ids(cls, values: list[int]) -> list[int]:
        seen: set[int] = set()
        unique_ids: list[int] = []
        for vid in values:
            if vid <= 0:
                raise ValueError("Vertical IDs must be positive integers")
            if vid not in seen:
                seen.add(vid)
                unique_ids.append(vid)
        return unique_ids

class studentVerticalResponse(BaseModel):
    id: str
    name: str | None = None
    student_id: str
    email: str
    branch: str | None = None
    year: str | None = None
    tags: list[str] | None = None
    verticals: list[str] | None = None

class piCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    tags: list[str] | None = Field(default=None, max_length=20)
    vertical: list[str] | None = Field(default=None, max_length=10)
    institution: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    accepting: bool = True
    profile_link: HttpUrl | None = None
    email: EmailStr | None = None

    @field_validator("name", "institution", "description")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be empty or whitespace")
        return cleaned

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip().lower()
            if not cleaned:
                return None
            if len(cleaned) > 255:
                raise ValueError("Email address too long")
            return cleaned
        return value

    @field_validator("profile_link")
    @classmethod
    def validate_profile_link_len(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is not None and len(str(value)) > 500:
            raise ValueError("Profile link must be at most 500 characters")
        return value

    @field_validator("tags", "vertical")
    @classmethod
    def normalize_tags(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        seen: set[str] = set()
        cleaned_list: list[str] = []
        for item in values:
            val = item.strip()
            if len(val) > 64:
                raise ValueError(f"Item '{val}' exceeds 64 characters")
            key = val.lower()
            if val and key not in seen:
                seen.add(key)
                cleaned_list.append(val)
        return cleaned_list or None


class piResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    tags: list[str] | None = None
    vertical: list[str] | None = None
    institution: str
    description: str | None = None
    accepting: bool
    profile_link: str | None = None
    email: str | None = None
    created_at: datetime

class piMatchResponse(piResponse):
    score: float

class profileLinkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=50)
    link: HttpUrl

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Link name cannot be empty")
        return cleaned

    @field_validator("link")
    @classmethod
    def validate_link_len(cls, value: HttpUrl) -> HttpUrl:
        if len(str(value)) > 500:
            raise ValueError("Link must be at most 500 characters")
        return value


class userProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=100)
    branch: str | None = Field(default=None, max_length=50)
    desc: str | None = Field(default=None, max_length=2000)
    profile_link: list[profileLinkInput] | None = Field(default=None, max_length=10)
    tags: list[str] | None = Field(default=None, max_length=20)
    verticals: list[str] | None = Field(default=None, max_length=10)

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must be at least 2 characters")
        return cleaned

    @field_validator("desc", "branch")
    @classmethod
    def strip_desc(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("tags", "verticals")
    @classmethod
    def normalize_string_list(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        seen: set[str] = set()
        cleaned_list: list[str] = []
        for item in values:
            val = item.strip()
            if len(val) > 64:
                raise ValueError(f"Item '{val}' exceeds 64 characters")
            key = val.lower()
            if val and key not in seen:
                seen.add(key)
                cleaned_list.append(val)
        return cleaned_list or None

class resourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    desc: str
    icon_name: str
    link: str
    gradient: str

class piMatchRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pi_id: int = Field(gt=0)
    request_details: dict[str, Any] | str | None = None

    @field_validator("request_details")
    @classmethod
    def validate_request_details(
        cls, value: dict[str, Any] | str | None
    ) -> dict[str, Any] | str | None:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            if not cleaned:
                return None
            if len(cleaned) > 5000:
                raise ValueError("request_details must be at most 5000 characters")
            return cleaned
        if len(value) == 0:
            return None
        if len(str(value)) > 5000:
            raise ValueError("request_details payload is too large")
        return value


class piMatchRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: str
    user_student_id: str
    pi_id: int
    pi_name: str
    request_details: dict[str, Any] | str | None = None
    status: str
    created_at: datetime

class publicUserProfile(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str | None = None
    student_id: str
    branch: str | None = None
    desc: str | None = None
    profile_link: list[profileLinkList] | None = None
    tags: list[str] | None = None
    verticals: list[str] | None = None
    created_at: datetime