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
        signing_key = settings.jwt_access_signing_key or settings.jwt_secret_key
        self._signing_key = signing_key.get_secret_value()
        self._verification_keys = [self._signing_key]
        if settings.jwt_access_verification_key is not None:
            alternate = settings.jwt_access_verification_key.get_secret_value()
            if alternate != self._signing_key:
                self._verification_keys.append(alternate)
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
            self._signing_key,
            algorithm=JWT_ALGORITHM,
        )

    def decode_access(self, token: str) -> AccessSession:
        for key in self._verification_keys:
            try:
                claims = jwt.decode(
                    token,
                    key,
                    algorithms=[JWT_ALGORITHM],
                    issuer=self._issuer,
                    options={"require": ["exp", "iat", "iss", "sub", "jti", "sid"]},
                )
            except jwt.InvalidSignatureError:
                continue
            except jwt.PyJWTError as exc:
                raise InvalidToken() from exc
            break
        else:
            raise InvalidToken()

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
