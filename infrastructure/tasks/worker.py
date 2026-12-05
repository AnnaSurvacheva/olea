from core.settings import get_settings
from infrastructure.tasks.celery_app import create_celery_app
from observability.celery_metrics import connect_worker_metrics

celery_app = create_celery_app(get_settings())
connect_worker_metrics()
