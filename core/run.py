"""Start the API without server fingerprints or query-string access logs."""

import os

import uvicorn

from core.logging_config import setup_logger


def main() -> None:
    setup_logger(write_file=os.getenv("APP_LOG_FILE", "true") == "true")
    uvicorn.run(
        "main:app",
        host=os.getenv("APP_HOST", "127.0.0.1"),
        port=8000,
        server_header=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
