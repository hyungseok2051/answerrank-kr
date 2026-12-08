"""멀티테넌트 데이터 모델: Agency → Client → PromptSet → Schedule → Run → Measurement."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from .utils import new_token, utcnow


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Agency(Base, TimestampMixin):
    __tablename__ = "agencies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    admin_email: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    plan_code: Mapped[str] = mapped_column(String(20), default="starter", nullable=False)
    brand_color: Mapped[str] = mapped_column(String(20), default="#4F46E5", nullable=False)
    logo_url: Mapped[str | None] = mapped_column(String(500))
    website: Mapped[str | None] = mapped_column(String(300))
    report_footer: Mapped[str | None] = mapped_column(String(500))
    contact_phone: Mapped[str | None] = mapped_column(String(50))
    default_lang: Mapped[str] = mapped_column(String(4), default="ko", nullable=False)
    hide_powered_by: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    api_key: Mapped[str] = mapped_column(String(80), unique=True, default=lambda: new_token(24), index=True)
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime)

    clients: Mapped[list["Client"]] = relationship(
        back_populates="agency", cascade="all, delete-orphan", order_by="Client.id"
    )


class Client(Base, TimestampMixin):
    __tablename__ = "clients"
    __table_args__ = (UniqueConstraint("agency_id", "name", name="uq_client_agency_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    brand_name: Mapped[str] = mapped_column(String(120), nullable=False)
    brand_aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    domain: Mapped[str | None] = mapped_column(String(200))
    industry: Mapped[str | None] = mapped_column(String(120))
    competitors: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    agency: Mapped[Agency] = relationship(back_populates="clients")
    prompt_sets: Mapped[list["PromptSet"]] = relationship(
        back_populates="client", cascade="all, delete-orphan", order_by="PromptSet.id"
    )
    runs: Mapped[list["Run"]] = relationship(back_populates="client", cascade="all, delete-orphan")
    measurements: Mapped[list["Measurement"]] = relationship(back_populates="client", cascade="all, delete-orphan")
    usages: Mapped[list["Usage"]] = relationship(back_populates="client", cascade="all, delete-orphan")
    reports: Mapped[list["Report"]] = relationship(back_populates="client", cascade="all, delete-orphan")


class PromptSet(Base, TimestampMixin):
    __tablename__ = "prompt_sets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    prompts: Mapped[list[str]] = mapped_column(JSON, default=list)
    engines: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["openai", "gemini"])
    frequency: Mapped[str] = mapped_column(String(20), default="weekly", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    client: Mapped[Client] = relationship(back_populates="prompt_sets")
    schedule: Mapped["Schedule | None"] = relationship(
        back_populates="prompt_set", cascade="all, delete-orphan", uselist=False
    )


class Schedule(Base, TimestampMixin):
    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    prompt_set_id: Mapped[int] = mapped_column(
        ForeignKey("prompt_sets.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    frequency: Mapped[str] = mapped_column(String(20), default="weekly", nullable=False)  # weekly|daily
    weekday: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 0=월
    hour_kst: Mapped[int] = mapped_column(Integer, default=9, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)

    prompt_set: Mapped[PromptSet] = relationship(back_populates="schedule")


class Run(Base, TimestampMixin):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=False)
    prompt_set_id: Mapped[int | None] = mapped_column(ForeignKey("prompt_sets.id", ondelete="SET NULL"))
    trigger: Mapped[str] = mapped_column(String(20), default="manual", nullable=False)  # manual|schedule|api|demo
    status: Mapped[str] = mapped_column(String(20), default="running", nullable=False)  # running|ok|partial|capped|error
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    answer_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))

    client: Mapped[Client] = relationship(back_populates="runs")
    measurements: Mapped[list["Measurement"]] = relationship(back_populates="run", cascade="all, delete-orphan")


class Measurement(Base, TimestampMixin):
    __tablename__ = "measurements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=False)
    prompt_set_id: Mapped[int | None] = mapped_column(ForeignKey("prompt_sets.id", ondelete="SET NULL"))
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    engine: Mapped[str] = mapped_column(String(30), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, nullable=False)
    response_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    brand_mentioned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    brand_rank: Mapped[int | None] = mapped_column(Integer)
    brand_mentions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sentiment: Mapped[str] = mapped_column(String(20), default="absent", nullable=False)
    sentiment_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    competitors: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    measured_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(7), index=True, nullable=False)

    run: Mapped[Run | None] = relationship(back_populates="measurements")
    client: Mapped[Client] = relationship(back_populates="measurements")


class Usage(Base, TimestampMixin):
    """클라이언트 × 과금월 단위 원가/호출 집계 (크레딧 하네스)."""

    __tablename__ = "usage"
    __table_args__ = (UniqueConstraint("client_id", "period", name="uq_usage_client_period"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=False)
    period: Mapped[str] = mapped_column(String(7), index=True, nullable=False)
    api_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped_calls: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)

    client: Mapped[Client] = relationship(back_populates="usages")


class Report(Base, TimestampMixin):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id", ondelete="CASCADE"), index=True, nullable=False)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=lambda: new_token(20))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    lang: Mapped[str] = mapped_column(String(4), default="ko", nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    branding: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    client: Mapped[Client] = relationship(back_populates="reports")


class FreeCheck(Base, TimestampMixin):
    """무료 3-프롬프트 GEO 진단 (리드 마그넷)."""

    __tablename__ = "free_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True, default=lambda: new_token(18))
    brand: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(120), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(200))
    prompts: Mapped[list[str]] = mapped_column(JSON, default=list)
    engines: Mapped[list[str]] = mapped_column(JSON, default=list)
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    lang: Mapped[str] = mapped_column(String(4), default="ko", nullable=False)
    ip_hash: Mapped[str | None] = mapped_column(String(64), index=True)


class Lead(Base, TimestampMixin):
    """가격/체크아웃 훅에서 수집한 B2B 리드 (Polar 웹훅·상담 신청)."""

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    agency_name: Mapped[str | None] = mapped_column(String(200))
    plan_code: Mapped[str | None] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(40), default="pricing", nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))
