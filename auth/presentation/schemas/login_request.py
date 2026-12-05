from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

from auth.domain.email import EMAIL_MAX_LENGTH, email_normalization
from auth.domain.password import MAX_PASSWORD_LENGTH

NormalizedEmail = Annotated[
    EmailStr,
    Field(max_length=EMAIL_MAX_LENGTH),
    AfterValidator(email_normalization),
]


class LoginRequest(BaseModel):
    """Request body for user authentication."""

    model_config = ConfigDict(extra="forbid")

    email: NormalizedEmail = Field(description="User email address.")
    password: str = Field(
        max_length=MAX_PASSWORD_LENGTH, repr=False, description="User password."
    )
