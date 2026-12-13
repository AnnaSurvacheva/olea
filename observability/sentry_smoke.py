from typing import Annotated

from celery import Celery  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends, HTTPException, status

from core.task_dispatcher import TaskDispatcher, TaskDispatchUnavailable
from core.task_routes import TaskAccepted, get_task_dispatcher

SMOKE_TASK = "system.sentry.smoke_error"
router = APIRouter(prefix="/_internal/sentry-smoke", include_in_schema=False)


class SentryApiSmokeError(RuntimeError):
    """Intentional exception from the non-production API smoke check."""


class SentryWorkerSmokeError(RuntimeError):
    """Intentional exception from the non-production worker smoke check."""


@router.post("/api")
async def fail_api() -> None:
    raise SentryApiSmokeError


@router.post("/worker", status_code=status.HTTP_202_ACCEPTED)
async def dispatch_failure(
    dispatcher: Annotated[TaskDispatcher, Depends(get_task_dispatcher)],
) -> TaskAccepted:
    try:
        task_id = await dispatcher.dispatch(SMOKE_TASK)
    except TaskDispatchUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Task broker unavailable"
        ) from None
    return TaskAccepted(task_id=task_id)


def register_smoke_task(app: Celery) -> None:
    @app.task(  # type: ignore[untyped-decorator]
        name=SMOKE_TASK,
        autoretry_for=(SentryWorkerSmokeError,),
        max_retries=1,
        retry_kwargs={"countdown": 1},
        ignore_result=True,
        shared=False,
    )
    def fail_worker() -> None:
        raise SentryWorkerSmokeError
