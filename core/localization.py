"""Language tags stored in user preferences and editorial content."""

from typing import Annotated

from pydantic import StringConstraints

DEFAULT_LOCALE = "en"
LOCALE_PATTERN = r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"
Locale = Annotated[str, StringConstraints(max_length=35, pattern=LOCALE_PATTERN)]
