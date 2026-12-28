"""
Pydantic request/response schemas (API contracts).
"""
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    email: str
    role: str
    created_at: datetime


class RegisterBody(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    email: Optional[EmailStr] = None
    password: str = Field(min_length=8, max_length=256)


class GoogleAuthBody(BaseModel):
    id_token: str = Field(min_length=10)


class RefreshBody(BaseModel):
    refresh_token: str = Field(min_length=10)


class StreamGrantBody(BaseModel):
    track_id: str = Field(min_length=1, max_length=128)


class LogoutBody(BaseModel):
    refresh_token: Optional[str] = None


class PairBody(BaseModel):
    pin: str = Field(min_length=4, max_length=32)


class MusicFolderBody(BaseModel):
    path: Optional[str] = Field(default=None, max_length=1024, description="Full path; null for the app's own folder")


class YoutubeBody(BaseModel):
    enabled: bool


class PhoneAccessBody(BaseModel):
    enabled: bool


class HumKeyBody(BaseModel):
    key: Optional[str] = Field(default=None, max_length=256, description="Google Gemini API key; null removes it")


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class AiShuffleBody(BaseModel):
    track_ids: List[str] = Field(
        default_factory=list, description="Ordered list of recently played track IDs (internal UUIDs or remote_ids)"
    )
