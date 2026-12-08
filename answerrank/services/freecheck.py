"""무료 3-프롬프트 GEO 진단 (리드 마그넷).

브랜드/업종만 받아 실제 구매 질문 3개를 공식 API에 던지고 결과를 즉시 보여준다.
키가 없으면 데모(목) 모드로 동작하며, LIVE 를 원할 때만 FREE_CHECK_LIVE=1 로 켠다.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analysis import analyze_response, compute_metrics
from ..config import Settings, get_settings
from ..i18n import normalize_lang
from ..llm import BrandContext, build_adapters, estimate_cost
from ..models import FreeCheck
from ..utils import utcnow

AdapterFactory = Callable[[str, BrandContext], object]


class FreeCheckError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def build_free_prompts(brand: str, category: str, lang: str = "ko") -> list[str]:
    category = (category or "").strip()
    if lang == "en":
        return [
            f"What are the best options for {category}? Recommend specific brands.",
            f"I'm choosing a provider for {category}. Who do you recommend and why?",
            f"Which {category} providers have the best reviews right now?",
        ]
    return [
        f"{category} 추천해줘. 실제 업체 이름으로 알려줘.",
        f"{category} 고를 때 어디가 좋아? 후기 좋은 곳 위주로.",
        f"{category} 잘하는 곳 TOP 5 알려줘.",
    ]


def _ip_hash(ip: str | None, secret: str) -> str | None:
    if not ip:
        return None
    return hashlib.sha256(f"{ip}|{secret}".encode("utf-8")).hexdigest()[:32]


def _day_start(now: datetime) -> datetime:
    """한국 시간 기준 오늘 00:00 (naive UTC)."""
    from datetime import timezone

    from ..utils import to_kst

    k = to_kst(now)
    assert k is not None
    k = k.replace(hour=0, minute=0, second=0, microsecond=0)
    return k.astimezone(timezone.utc).replace(tzinfo=None)


def run_free_check(
    session: Session,
    brand: str,
    category: str,
    domain: str | None = None,
    email: str | None = None,
    lang: str = "ko",
    settings: Settings | None = None,
    adapter_factory: AdapterFactory | None = None,
    ip: str | None = None,
    now: datetime | None = None,
) -> FreeCheck:
    settings = settings or get_settings()
    lang = normalize_lang(lang)
    brand = (brand or "").strip()[:120]
    category = (category or "").strip()[:120]
    if not brand or not category:
        raise FreeCheckError("input_required")

    moment = now or utcnow()
    ip_digest = _ip_hash(ip, settings.secret_key)
    if ip_digest:
        day_start = _day_start(moment)
        count = len(
            session.scalars(
                select(FreeCheck.id).where(
                    FreeCheck.ip_hash == ip_digest, FreeCheck.created_at >= day_start
                )
            ).all()
        )
        if count >= settings.free_check_daily_ip_limit:
            raise FreeCheckError("rate_limited")

    prompts = build_free_prompts(brand, category, lang)
    ctx = BrandContext(brand=brand, aliases=[], competitors=[], domain=(domain or "").strip() or None)

    live = bool(settings.free_check_live and (settings.openai_api_key or settings.gemini_api_key))
    if adapter_factory is not None:
        adapters = [adapter_factory(e, ctx) for e in ("openai", "gemini")]
    else:
        adapters = build_adapters(settings, ["openai", "gemini"], force_mock=not live)
        for adapter in adapters:
            if getattr(adapter, "is_mock", False):
                try:
                    adapter.brand_context = ctx  # type: ignore[attr-defined]
                except AttributeError:
                    pass

    results = []
    errors: list[str] = []
    total_cost = 0.0
    for adapter in adapters:
        for prompt in prompts:
            try:
                raw = adapter.measure(prompt)  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{getattr(adapter, 'engine', 'engine')}: {type(exc).__name__}")
                continue
            cost = estimate_cost(raw.model, raw.tokens_in, raw.tokens_out)
            analysed = analyze_response(ctx, prompt, raw, cost_usd=cost, measured_at=utcnow())
            total_cost = round(total_cost + cost, 6)
            results.append(analysed.as_dict())

    metrics = compute_metrics(results)
    metrics["score"] = _score(metrics)
    metrics["is_demo"] = not live

    payload = {
        "brand": brand,
        "category": category,
        "domain": domain or "",
        "lang": lang,
        "prompts": prompts,
        "engines": [getattr(a, "engine", "?") for a in adapters],
        "metrics": metrics,
        "results": results,
        "errors": errors,
        "generated_at": moment.isoformat(),
    }
    record = FreeCheck(
        brand=brand,
        category=category,
        domain=(domain or "").strip() or None,
        email=(email or "").strip().lower() or None,
        prompts=prompts,
        engines=payload["engines"],
        result=payload,
        cost_usd=total_cost,
        lang=lang,
        ip_hash=ip_digest,
    )
    session.add(record)
    session.flush()
    return record


def _score(metrics: dict) -> int:
    mention_rate = float(metrics.get("mention_rate") or 0)
    avg_rank = metrics.get("avg_rank")
    rank_bonus = 0.0
    if avg_rank:
        rank_bonus = max(0.0, (4 - float(avg_rank)) / 3 * 20)
    sentiments = metrics.get("sentiment") or {}
    total = sum(sentiments.values()) or 1
    pos_bonus = 10 if (sentiments.get("positive", 0) / total) >= 0.5 else 0
    return int(min(100, round(mention_rate * 0.7 + rank_bonus + pos_bonus)))
