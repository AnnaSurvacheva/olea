"""Request schema for refresh-token rotation."""

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class RefreshRequest(BaseModel):
    """Accept an opaque refresh token without exposing it in representations."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: SecretStr = Field(min_length=1, max_length=512)
