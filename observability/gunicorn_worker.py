from uvicorn_worker import UvicornWorker  # type: ignore[import-untyped]


class OleaWorker(UvicornWorker):  # type: ignore[misc]
    CONFIG_KWARGS = {
        **UvicornWorker.CONFIG_KWARGS,
        "access_log": False,
        "server_header": False,
    }
