from dataclasses import dataclass


@dataclass(frozen=True)
class AccessSession:
    user_id: int
    family_id: str
