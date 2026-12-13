class AuthError(Exception):
    """Base error for the authentication module."""


class PasswordServiceBusy(AuthError):
    """The bounded password verification queue has no capacity."""


class EmailAlreadyRegistered(AuthError):
    def __init__(self, email: str) -> None:
        self.email = email
        super().__init__(f"Email {email} is already registered")


class WeakPassword(AuthError):
    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"Password is too weak: {reason}")


class InvalidCredentials(AuthError):
    def __init__(self) -> None:
        super().__init__("Invalid email or password")


class InvalidToken(AuthError):
    def __init__(self) -> None:
        super().__init__("Invalid or expired access token")


class InvalidRefreshToken(AuthError):
    """Represent every refresh-token validation failure with one safe message."""

    def __init__(self) -> None:
        super().__init__("Invalid refresh token")


class InvalidPasswordResetToken(AuthError):
    """Represent every invalid or expired password-reset token safely."""

    def __init__(self) -> None:
        super().__init__("Invalid password reset token")
