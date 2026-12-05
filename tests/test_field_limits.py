import pytest
from pydantic import ValidationError

from questions.presentation.schemas.question import QuestionCreate
from users.presentation.schemas.user import UpdateProfileRequest


@pytest.mark.parametrize("field,limit", [("display_name", 100), ("timezone", 64)])
def test_profile_fields_reject_excessive_lengths(field: str, limit: int) -> None:
    with pytest.raises(ValidationError):
        UpdateProfileRequest.model_validate({field: "x" * (limit + 1)})


def test_question_rejects_excessive_length() -> None:
    with pytest.raises(ValidationError):
        QuestionCreate(question="x" * 301, for_day="2030-01-01")  # type: ignore[arg-type]
