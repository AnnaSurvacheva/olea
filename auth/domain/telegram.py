"""Verify Telegram Mini App initialization data before using its identity."""

import hmac
import json
import re
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from urllib.parse import parse_qsl

MAX_INIT_DATA_AGE_SECONDS = 900


class InvalidTelegramData(ValueError):
    pass


@dataclass(frozen=True)
class TelegramIdentity:
    user_id: int
    auth_date: int
    launch_digest: str


def verify_telegram_data(
    init_data: str, bot_token: str, now: datetime, max_age_seconds: int
) -> TelegramIdentity:
    try:
        fields = parse_qsl(
            init_data,
            strict_parsing=True,
            keep_blank_values=True,
            errors="strict",
            max_num_fields=32,
        )
        data = dict(fields)
        if len(fields) != len(data) or any(
            not re.fullmatch(r"[a-zA-Z0-9_]+", key) or "\n" in value or "\r" in value
            for key, value in fields
        ):
            raise InvalidTelegramData
        claimed_hash = data.pop("hash")
        if not re.fullmatch(r"[0-9a-f]{64}", claimed_hash):
            raise InvalidTelegramData
        check_string = "\n".join(f"{key}={data[key]}" for key in sorted(data))
        secret = hmac.digest(b"WebAppData", bot_token.encode(), "sha256")
        actual_hash = hmac.digest(secret, check_string.encode(), "sha256").hex()
        if not hmac.compare_digest(actual_hash, claimed_hash):
            raise InvalidTelegramData

        auth_date = int(data["auth_date"])
        age = int(now.timestamp()) - auth_date
        if age < -30 or age > max_age_seconds:
            raise InvalidTelegramData
        user_id = json.loads(data["user"])["id"]
        if type(user_id) is not int or not 0 < user_id < 2**52:
            raise InvalidTelegramData
        return TelegramIdentity(
            user_id=user_id,
            auth_date=auth_date,
            launch_digest=sha256(bytes.fromhex(actual_hash)).hexdigest(),
        )
    except (KeyError, ValueError, TypeError, UnicodeError) as exc:
        raise InvalidTelegramData("Invalid or expired Telegram sign-in data") from exc
