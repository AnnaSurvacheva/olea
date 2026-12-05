from uvicorn_worker import UvicornWorker  # type: ignore[import-untyped]


class OleaWorker(UvicornWorker):
    CONFIG_KWARGS = {
        **UvicornWorker.CONFIG_KWARGS,
        "access_log": False,
        "server_header": False,
    }
