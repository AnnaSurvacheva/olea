"""Start the API without server fingerprints or query-string access logs."""

import uvicorn

from core.logging_config import setup_logger


def main() -> None:
    setup_logger()
    uvicorn.run(
        "main:app", host="127.0.0.1", port=8000, server_header=False, access_log=False
    )


if __name__ == "__main__":
    main()
