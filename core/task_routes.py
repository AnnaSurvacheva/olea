from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from core.task_dispatcher import PING_TASK, TaskDispatcher, TaskDispatchUnavailable

router = APIRouter(prefix="/system/tasks", tags=["Tasks"])


class PingRequest(BaseModel):
    idempotency_key: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]*$"
    )
    delay_seconds: int = Field(default=0, ge=0, le=20)


class TaskAccepted(BaseModel):
    task_id: str


async def get_task_dispatcher(request: Request) -> TaskDispatcher:
    return cast(TaskDispatcher, request.app.state.task_dispatcher)


@router.post("/ping", status_code=status.HTTP_202_ACCEPTED, responses={503: {}})
async def dispatch_ping(
    body: PingRequest,
    dispatcher: Annotated[TaskDispatcher, Depends(get_task_dispatcher)],
) -> TaskAccepted:
    try:
        task_id = await dispatcher.dispatch(
            PING_TASK,
            idempotency_key=body.idempotency_key,
            delay_seconds=body.delay_seconds,
        )
    except TaskDispatchUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="Task broker unavailable"
        ) from None
    return TaskAccepted(task_id=task_id)
