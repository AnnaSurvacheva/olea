from pydantic import BaseModel, ConfigDict, Field, SecretStr

from auth.domain.password import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH
from auth.presentation.schemas.login_request import NormalizedEmail


class PasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: NormalizedEmail


class PasswordResetConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr = Field(min_length=1, max_length=512)
    new_password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
        pattern=r"^[!-~]+$",
        repr=False,
    )


class PasswordResetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detail: str = Field(max_length=256)
