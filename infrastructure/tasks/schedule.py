from datetime import UTC, datetime
from math import floor

from celery.beat import BeatLazyFunc  # type: ignore[import-untyped]
from celery.schedules import crontab, schedstate, schedule  # type: ignore[import-untyped]

from core.dates import utc_now
from core.settings import Settings
from core.task_dispatcher import PING_TASK

DISPATCH_REMINDERS = "reminders.dispatch_due"
SEND_REMINDER = "reminders.send_one"
CLEANUP_TOKENS = "auth.cleanup_expired_tokens"
CLEANUP_METADATA = "system.cleanup_old_metadata"
PROCESS_PUSH_OUTBOX = "notifications.process_outbox"
DISPATCH_PASSWORD_RESETS = "email.dispatch_password_resets"


def slot_start(timestamp: float, seconds: int) -> int:
    return floor(timestamp / seconds) * seconds


class ReminderSchedule(schedule):  # type: ignore[misc]
    """Keep reminder windows aligned to UTC across scheduler restarts."""

    def is_due(self, last_run_at: datetime) -> schedstate:
        now = self.now().timestamp()
        seconds = int(self.seconds)
        slot = slot_start(now, seconds)
        return schedstate(last_run_at.timestamp() < slot, slot + seconds - now)


def reminder_slot(seconds: int) -> str:
    return datetime.fromtimestamp(
        slot_start(utc_now().timestamp(), seconds), UTC
    ).isoformat()


def ping_key(seconds: int) -> str:
    return f"beat-{slot_start(utc_now().timestamp(), seconds)}"


def periodic_schedule(settings: Settings) -> dict[str, dict[str, object]]:
    return {
        "cleanup-old-metadata": {
            "task": CLEANUP_METADATA,
            "schedule": 300,
            "options": {"expires": 120, "ignore_result": True},
        },
        "dispatch-password-resets": {
            "task": DISPATCH_PASSWORD_RESETS,
            "schedule": 30,
            "options": {"expires": 30, "ignore_result": True},
        },
        "process-push-outbox": {
            "task": PROCESS_PUSH_OUTBOX,
            "schedule": settings.push_outbox_interval_seconds,
            "options": {
                "expires": settings.push_outbox_interval_seconds,
                "ignore_result": True,
            },
        },
        "dispatch-reminders": {
            "task": DISPATCH_REMINDERS,
            "schedule": ReminderSchedule(settings.reminder_tick_seconds),
            "kwargs": {
                "scheduled_for": BeatLazyFunc(
                    reminder_slot, settings.reminder_tick_seconds
                ),
            },
            "options": {
                "expires": settings.reminder_tick_seconds,
                "ignore_result": True,
            },
        },
        "cleanup-refresh-tokens": {
            "task": CLEANUP_TOKENS,
            "schedule": crontab(
                hour=settings.token_cleanup_hour_utc,
                minute=settings.token_cleanup_minute_utc,
            ),
            "options": {"expires": 3600, "ignore_result": True},
        },
        "worker-heartbeat": {
            "task": PING_TASK,
            "schedule": settings.worker_ping_interval_seconds,
            "kwargs": {
                "idempotency_key": BeatLazyFunc(
                    ping_key, settings.worker_ping_interval_seconds
                )
            },
            "options": {
                "expires": settings.worker_ping_interval_seconds,
                "ignore_result": True,
            },
        },
    }
