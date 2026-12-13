from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt

from auth.domain.entities.access_session import AccessSession
from auth.domain.exceptions import InvalidToken
from core.settings import Settings

JWT_ALGORITHM = "HS256"


class JwtTokenService:
    """Issues signed access tokens using JWT."""

    def __init__(self, settings: Settings) -> None:
        self._secret_key = settings.jwt_secret_key.get_secret_value()
        self._issuer = settings.jwt_issuer
        self._ttl_minutes = settings.access_token_ttl_minutes

    def issue_access(self, user_id: int, family_id: str) -> str:
        now = datetime.now(UTC)
        expires_at = now + timedelta(minutes=self._ttl_minutes)

        claims = {
            "sub": str(user_id),
            "sid": family_id,
            "iss": self._issuer,
            "iat": now,
            "exp": expires_at,
            "jti": str(uuid4()),
            "typ": "access",
        }

        return jwt.encode(
            claims,
            self._secret_key,
            algorithm=JWT_ALGORITHM,
        )

    def decode_access(self, token: str) -> AccessSession:
        try:
            claims = jwt.decode(
                token,
                self._secret_key,
                algorithms=[JWT_ALGORITHM],
                issuer=self._issuer,
                options={"require": ["exp", "iat", "iss", "sub", "jti", "sid"]},
            )
        except jwt.PyJWTError as exc:
            raise InvalidToken() from exc

        if claims.get("typ") != "access":
            raise InvalidToken()

        try:
            user_id = int(claims["sub"])
            family_id = (
                str(UUID(claims["sid"])) if isinstance(claims["sid"], str) else ""
            )
        except (TypeError, ValueError) as exc:
            raise InvalidToken() from exc
        if user_id < 1 or user_id > 2_147_483_647 or not family_id:
            raise InvalidToken()
        return AccessSession(user_id, family_id)
