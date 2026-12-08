"""주간/일간 측정 스케줄 계산과 크론 틱.

Render Cron Job 이 `python -m answerrank.scheduler tick` 을 호출하거나,
`POST /api/internal/cron/tick` (X-Cron-Secret) 으로 같은 일을 한다.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..models import Client, PromptSet, Schedule
from ..utils import KST, to_kst, utcnow
from .runner import AdapterFactory, RunSummary, run_prompt_set


def compute_next_run(
    frequency: str,
    weekday: int = 0,
    hour_kst: int = 9,
    after: datetime | None = None,
) -> datetime:
    """다음 실행 시각을 naive UTC로 반환."""
    after_kst = to_kst(after or utcnow()) or datetime.now(KST)
    hour = min(max(int(hour_kst), 0), 23)
    candidate = after_kst.replace(hour=hour, minute=0, second=0, microsecond=0)
    if frequency == "daily":
        if candidate <= after_kst:
            candidate += timedelta(days=1)
    else:  # weekly
        target = min(max(int(weekday), 0), 6)
        days_ahead = (target - candidate.weekday()) % 7
        candidate += timedelta(days=days_ahead)
        if candidate <= after_kst:
            candidate += timedelta(days=7)
    return candidate.astimezone(timezone.utc).replace(tzinfo=None)


def due_schedules(session: Session, now: datetime | None = None, limit: int = 20) -> list[Schedule]:
    moment = now or utcnow()
    stmt = (
        select(Schedule)
        .join(PromptSet, Schedule.prompt_set_id == PromptSet.id)
        .join(Client, PromptSet.client_id == Client.id)
        .where(
            Schedule.is_active.is_(True),
            Schedule.next_run_at.is_not(None),
            Schedule.next_run_at <= moment,
            PromptSet.is_active.is_(True),
            Client.is_active.is_(True),
        )
        .order_by(Schedule.next_run_at.asc())
        .limit(limit)
    )
    return list(session.scalars(stmt).all())


def tick(
    session: Session,
    settings: Settings | None = None,
    now: datetime | None = None,
    adapter_factory: AdapterFactory | None = None,
    limit: int = 20,
) -> list[RunSummary]:
    settings = settings or get_settings()
    moment = now or utcnow()
    results: list[RunSummary] = []
    for schedule in due_schedules(session, moment, limit=limit):
        prompt_set = schedule.prompt_set
        client = prompt_set.client if prompt_set else None
        if not prompt_set or not client:
            schedule.is_active = False
            continue
        summary = run_prompt_set(
            session,
            client,
            prompt_set,
            trigger="schedule",
            settings=settings,
            adapter_factory=adapter_factory,
            now=moment,
        )
        schedule.last_run_at = moment
        schedule.next_run_at = compute_next_run(
            schedule.frequency, schedule.weekday, schedule.hour_kst, after=moment
        )
        session.flush()
        results.append(summary)
    return results
