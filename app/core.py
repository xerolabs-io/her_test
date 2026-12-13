from functools import lru_cache
from typing import Literal

from fastapi import Depends, status, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, AliasChoices
from pydantic_settings import BaseSettings, SettingsConfigDict

from slowapi import Limiter
from slowapi.util import get_remote_address
import re
import jwt

import base64
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    APP_NAME: str = "HER Club IIIT-Bh"
    APP_VERSION: str = "0.1.0"
    APP_ENV: Literal["development", "production"] = "development"
    SECRET_KEY: str = Field(min_length=32)
    DATABASE_URL: str = Field(min_length=10)
    CORS_ORIGINS: list[str] = ["http://127.0.0.1:8000", "http://localhost:8000", "https://mouktikpanda1648.github.io"]

    # for custom google_cloud console auth
    GOOGLE_CLIENT_ID: str = Field(min_length=10)
    GEMINI_API_KEY: str | None = None

    # Firebase admin auth details
    SERVICE_ACCOUNT_KEY_PATH: str = Field(
        default="serviceAccountKey.json",
        validation_alias=AliasChoices("FIREBASE_KEY_PATH", "SERVICE_ACCOUNT_KEY_PATH"),
    )

    # secret key
    SESSION_SECRET: str = Field(min_length=32)

    # session expires time
    SESSION_EXPIRE_SECONDS: int = 86400  # 24 hours

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

@lru_cache
def get_settings() -> Settings:
    return Settings()

# initialization of smart config
settings = get_settings()

# initialization of the rate limiter
limiter = Limiter(key_func=get_remote_address)

#initialization security schema
security_scheme = HTTPBearer()

# ID Parser
# courses details
COURSE_MAP = {
    "B": "B.Tech"
}

# branch details
BRANCH_MAP = {
    "1": "CSE",
    "2": "ETC",
    "3": "EEE",
    "4": "IT",
    "5": "CE"
}

# regex to validate the id if the id provided is correct or not
ID_PATERN = re.compile(r"^([A-Za-z])(\d)(\d{2})(\d{3})$")

# Matches b followed by digits and college domain (e.g., b226045@iiit-bh.ac.in)
STUDENT_EMAIL_REGEX = re.compile(r"^b[1-5]\d{5}@iiit-bh\.ac\.in$", re.IGNORECASE)


def parse_student_id(student_id: str) -> dict[str, str]:
    """
        Parse a student ID like 'B225012' into:
          - Course: 'B.Tech'
          - Branch: e.g. 'CSE' (mapped from 1-4)
          - Batch: e.g. '2025 to 2029' (4-year duration from 2-digit admission year)
          - ID: e.g. '012' (last 3 digits)
        """

    cleaned = student_id.strip().upper()
    match = ID_PATERN.match(cleaned)
    if not match:
        raise ValueError(f"Invalid student ID: {student_id}")

    course_code, branch_code, batch_yr, roll_no = match.groups()

    course = COURSE_MAP.get(course_code)
    if not course:
        raise ValueError(f"Unknown course code: {course_code} in student ID: {student_id}")

    branch = BRANCH_MAP.get(branch_code)
    if not branch:
        raise ValueError(f"Unknown branch: {branch_code} in student ID: {student_id}")

    start_yr = 2000 + int(batch_yr)
    end_yr = start_yr + 4
    batch = f"{start_yr} to {end_yr}"

    return {
        "course": course,
        "branch": branch,
        "batch": batch,
        "id": roll_no
    }

# function to verify the bearer session jwt issued during the login process
def get_current_user(
        res: HTTPAuthorizationCredentials = Depends(security_scheme)
) -> dict:
    try:
        return jwt.decode(res.credentials, settings.SESSION_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please sign in again."
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session token.",
        )

def parse_public_key(public_key_b64: str) -> Ed25519PublicKey:
    """Decode a base64 SPKI Ed25519 public key (exported by browser Web Crypto API)."""
    der_bytes = base64.b64decode(public_key_b64.strip(), validate=True)
    key = serialization.load_der_public_key(der_bytes)
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("Invalid Public Key Format.")
    return key