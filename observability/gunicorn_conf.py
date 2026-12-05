import os

from prometheus_client import multiprocess

from core.logging_config import setup_logger

bind = f"{os.getenv('APP_HOST', '0.0.0.0')}:8000"
workers = int(os.getenv("GUNICORN_WORKERS", "2"))
worker_class = "observability.gunicorn_worker.OleaWorker"
accesslog = None
control_socket_disable = True


def post_fork(server: object, worker: object) -> None:
    setup_logger(write_file=False)


def child_exit(server: object, worker) -> None:
    multiprocess.mark_process_dead(worker.pid)
