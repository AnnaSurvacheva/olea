import logging.config
from contextvars import ContextVar
from pathlib import Path

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def setup_logger(level: str = "INFO", *, write_file: bool = True) -> None:
    handlers: dict[str, dict[str, str | int]] = {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "default",
            "stream": "ext://sys.stdout",
        },
    }
    if write_file:
        Path("logs").mkdir(exist_ok=True)
        handlers["file"] = {
            "class": "logging.handlers.RotatingFileHandler",
            "formatter": "default",
            "filename": "logs/app.log",
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 3,
            "encoding": "utf-8",
        }
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "default": {
                    "format": (
                        "%(asctime)s | %(levelname)-8s | %(name)s | "
                        "%(filename)s | %(message)s"
                    ),
                },
            },
            "handlers": handlers,
            "root": {
                "level": level,
                "handlers": list(handlers),
            },
            "loggers": {
                "sqlalchemy.engine": {"level": "WARNING"},
                "uvicorn.access": {"level": "WARNING"},
            },
        }
    )
