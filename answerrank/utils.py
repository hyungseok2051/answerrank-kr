"""공통 시간/문자 유틸."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def utcnow() -> datetime:
    """DB에는 naive UTC로 저장한다."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def to_kst(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(KST)


def fmt_kst(dt: datetime | None, fmt: str = "%Y.%m.%d %H:%M") -> str:
    k = to_kst(dt)
    return k.strftime(fmt) if k else "-"


def billing_period(dt: datetime | None = None) -> str:
    """한국 시간 기준 과금 월 (YYYY-MM)."""
    k = to_kst(dt or utcnow())
    return k.strftime("%Y-%m")


def period_bounds(period: str) -> tuple[datetime, datetime]:
    """'YYYY-MM' → (KST 월초, 다음 월초) 를 naive UTC로 변환."""
    year, month = (int(x) for x in period.split("-"))
    start_k = datetime(year, month, 1, tzinfo=KST)
    end_k = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=KST)
    return (
        start_k.astimezone(timezone.utc).replace(tzinfo=None),
        end_k.astimezone(timezone.utc).replace(tzinfo=None),
    )


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_token(nbytes: int = 18) -> str:
    return secrets.token_urlsafe(nbytes)


def slugify_ko(text: str, fallback: str = "agency") -> str:
    base = re.sub(r"[^0-9a-zA-Z가-힣]+", "-", text.strip()).strip("-").lower()
    return base[:48] or fallback


def mask_secret(value: str | None, keep: int = 4) -> str:
    if not value:
        return "(미설정)"
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "…" + "*" * 4
