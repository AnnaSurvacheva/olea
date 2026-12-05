from core.settings import get_settings
from infrastructure.tasks.celery_app import create_celery_app

celery_app = create_celery_app(get_settings())
