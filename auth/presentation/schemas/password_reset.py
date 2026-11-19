from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr

from auth.domain.password import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH


class PasswordResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr


class PasswordResetConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: SecretStr
    new_password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
        pattern=r"^[!-~]+$",
    )


class PasswordResetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detail: str
