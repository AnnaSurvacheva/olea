from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
import pytest
from pydantic import SecretStr

from auth.domain.entities.access_session import AccessSession
from auth.domain.exceptions import InvalidToken
from auth.infrastructure.jwt_service import (
    JWT_ALGORITHM,
    JwtTokenService,
)
from core.settings import Settings

FAMILY_ID = "18e96acc-d450-46c1-9257-a85913476cad"


def test_issue_access_contains_expected_claims_and_ttl() -> None:
    ttl_minutes = 15
    settings = Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        jwt_issuer="test-app",
        access_token_ttl_minutes=ttl_minutes,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)

    token = service.issue_access(user_id=42, family_id=FAMILY_ID)

    claims = jwt.decode(
        token,
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[JWT_ALGORITHM],
        issuer=settings.jwt_issuer,
    )

    assert claims["sub"] == "42"
    assert claims["sid"] == FAMILY_ID
    assert claims["iss"] == "test-app"
    assert claims["typ"] == "access"
    assert claims["exp"] - claims["iat"] == ttl_minutes * 60

    # Если jti — некорректный UUID, UUID(...) выбросит ValueError.
    UUID(claims["jti"])


def test_each_access_token_has_unique_jti() -> None:
    settings = Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        jwt_issuer="test-app",
        access_token_ttl_minutes=15,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)
    secret = settings.jwt_secret_key.get_secret_value()

    first = jwt.decode(
        service.issue_access(42, FAMILY_ID),
        secret,
        algorithms=[JWT_ALGORITHM],
        issuer=settings.jwt_issuer,
    )
    second = jwt.decode(
        service.issue_access(42, FAMILY_ID),
        secret,
        algorithms=[JWT_ALGORITHM],
        issuer=settings.jwt_issuer,
    )

    assert first["jti"] != second["jti"]


@pytest.mark.parametrize(
    "claims",
    [
        {
            "sub": "42",
            "sid": FAMILY_ID,
            "iss": "test-app",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) - timedelta(minutes=1),
            "jti": "expired-token",
            "typ": "access",
        },
        {
            "sub": "42",
            "sid": FAMILY_ID,
            "iss": "another-app",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=1),
            "jti": "foreign-issuer",
            "typ": "access",
        },
        {
            "sub": "42",
            "sid": FAMILY_ID,
            "iss": "test-app",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=1),
            "jti": "wrong-type",
            "typ": "refresh",
        },
    ],
)
def test_decode_rejects_expired_foreign_issuer_and_wrong_type(
    claims: dict[str, str | datetime],
) -> None:
    settings = Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        jwt_issuer="test-app",
        access_token_ttl_minutes=15,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)
    token = jwt.encode(
        claims,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(InvalidToken):
        service.decode_access(token)


def test_decode_rejects_invalid_signature() -> None:
    settings = Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        jwt_issuer="test-app",
        access_token_ttl_minutes=15,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)
    token = JwtTokenService(
        Settings(
            jwt_secret_key=SecretStr("different-test-secret-for-unit-tests-32-bytes"),
            jwt_issuer="test-app",
            access_token_ttl_minutes=15,
            dummy_password_hash="dummy-hash",
        )
    ).issue_access(42, FAMILY_ID)

    with pytest.raises(InvalidToken):
        service.decode_access(token)


def test_access_signing_key_rotates_without_breaking_in_flight_tokens() -> None:
    legacy = SecretStr("legacy-access-signing-key-for-unit-tests")
    replacement = SecretStr("second-access-signing-key-for-unit-tests")
    settings = Settings(jwt_secret_key=legacy, dummy_password_hash="dummy-hash")
    before = JwtTokenService(settings)
    prepared = JwtTokenService(
        settings.model_copy(update={"jwt_access_verification_key": replacement})
    )
    rotated = JwtTokenService(
        settings.model_copy(
            update={
                "jwt_access_signing_key": replacement,
                "jwt_access_verification_key": legacy,
            }
        )
    )
    completed = JwtTokenService(
        settings.model_copy(update={"jwt_access_signing_key": replacement})
    )
    old_token = before.issue_access(42, FAMILY_ID)
    new_token = rotated.issue_access(42, FAMILY_ID)
    expected = AccessSession(42, FAMILY_ID)
    assert prepared.decode_access(new_token) == expected
    assert rotated.decode_access(old_token) == expected
    assert completed.decode_access(new_token) == expected
    with pytest.raises(InvalidToken):
        completed.decode_access(old_token)


def test_decode_rejects_unsigned_token() -> None:
    settings = Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        jwt_issuer="test-app",
        access_token_ttl_minutes=15,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)
    token = jwt.encode(
        {
            "sub": "42",
            "sid": FAMILY_ID,
            "iss": "test-app",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=1),
            "jti": "unsigned-token",
            "typ": "access",
        },
        key="",
        algorithm="none",
    )

    with pytest.raises(InvalidToken):
        service.decode_access(token)


def test_decode_returns_user_id_for_valid_token() -> None:
    settings = Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        jwt_issuer="test-app",
        access_token_ttl_minutes=15,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)

    assert service.decode_access(service.issue_access(42, FAMILY_ID)) == AccessSession(
        42, FAMILY_ID
    )


def test_decode_rejects_non_integer_subject() -> None:
    settings = Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        jwt_issuer="test-app",
        access_token_ttl_minutes=15,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)
    token = jwt.encode(
        {
            "sub": "not-an-integer",
            "sid": FAMILY_ID,
            "iss": "test-app",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=1),
            "jti": "invalid-subject",
            "typ": "access",
        },
        settings.jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(InvalidToken):
        service.decode_access(token)


@pytest.mark.parametrize(
    "missing_claim", ["sub", "sid", "iss", "iat", "exp", "jti", "typ"]
)
def test_decode_rejects_missing_required_claims(missing_claim: str) -> None:
    settings = Settings(
        jwt_secret_key=SecretStr("test-secret-for-unit-tests-32-bytes"),
        jwt_issuer="test-app",
        access_token_ttl_minutes=15,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)
    claims: dict[str, str | datetime] = {
        "sub": "42",
        "sid": FAMILY_ID,
        "iss": "test-app",
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + timedelta(minutes=1),
        "jti": "required-claim-test",
        "typ": "access",
    }
    del claims[missing_claim]
    token = jwt.encode(
        claims,
        settings.jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )

    with pytest.raises(InvalidToken):
        service.decode_access(token)


def test_decode_rejects_algorithm_other_than_fixed_allowlist() -> None:
    settings = Settings(
        jwt_secret_key=SecretStr(
            "test-secret-for-unit-tests-with-more-than-sixty-four-characters-0123456789"
        ),
        jwt_issuer="test-app",
        access_token_ttl_minutes=15,
        dummy_password_hash="dummy-hash",
    )
    service = JwtTokenService(settings)
    token = jwt.encode(
        {
            "sub": "42",
            "sid": FAMILY_ID,
            "iss": "test-app",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=1),
            "jti": "wrong-algorithm",
            "typ": "access",
        },
        settings.jwt_secret_key.get_secret_value(),
        algorithm="HS512",
    )

    assert JWT_ALGORITHM == "HS256"
    with pytest.raises(InvalidToken):
        service.decode_access(token)
