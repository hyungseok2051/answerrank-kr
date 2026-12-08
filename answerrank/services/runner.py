"""측정 실행 하네스: 크레딧 확인 → 공식 API 호출 → 분석 → 저장 → 사용량 누적."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analysis import MeasurementResult, analyze_response
from ..config import Settings, get_settings
from ..llm import AdapterError, BrandContext, LLMAdapter, build_adapters, estimate_cost, estimate_prompt_cost
from ..models import Client, Measurement, PromptSet, Run
from ..utils import billing_period, utcnow
from .credits import CreditDecision, CreditHarness, plan_for

AdapterFactory = Callable[[str, BrandContext], LLMAdapter]


@dataclass
class RunSummary:
    status: str
    answer_count: int = 0
    skipped_count: int = 0
    cost_usd: float = 0.0
    run_id: int | None = None
    message: str = ""
    measurements: list[MeasurementResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    decision: CreditDecision | None = None


def _default_adapters(settings: Settings, engines: list[str], ctx: BrandContext) -> dict[str, LLMAdapter]:
    adapters: dict[str, LLMAdapter] = {}
    for adapter in build_adapters(settings, engines):
        if getattr(adapter, "is_mock", False):
            # 목 어댑터가 브랜드/경쟁사를 알고 그럴듯한 답변을 만들도록 컨텍스트를 주입한다.
            try:
                adapter.brand_context = ctx  # type: ignore[attr-defined]
            except AttributeError:
                pass
        adapters[adapter.engine] = adapter
    return adapters


def run_prompt_set(
    session: Session,
    client: Client,
    prompt_set: PromptSet,
    trigger: str = "manual",
    engines: list[str] | None = None,
    settings: Settings | None = None,
    adapter_factory: AdapterFactory | None = None,
    now: datetime | None = None,
    max_cost_usd: float | None = None,
) -> RunSummary:
    settings = settings or get_settings()
    ctx = BrandContext(
        brand=client.brand_name,
        aliases=list(client.brand_aliases or []),
        competitors=list(client.competitors or []),
        domain=client.domain,
    )
    requested_engines = engines or list(prompt_set.engines or ["openai", "gemini"])
    if adapter_factory is not None:
        adapters = {engine: adapter_factory(engine, ctx) for engine in requested_engines}
    else:
        adapters = _default_adapters(settings, requested_engines, ctx)

    prompts = [p for p in (prompt_set.prompts or []) if str(p).strip()]
    started = now or utcnow()
    run = Run(
        client_id=client.id,
        prompt_set_id=prompt_set.id,
        trigger=trigger,
        status="running",
        started_at=started,
    )
    session.add(run)
    session.flush()

    harness = CreditHarness(session, period=billing_period(started))
    plan = plan_for(client)
    summary = RunSummary(status="ok", run_id=run.id)

    if not prompts:
        run.status = "error"
        run.note = "프롬프트가 비어 있습니다."
        run.finished_at = utcnow()
        summary.status = "error"
        summary.message = run.note
        session.flush()
        return summary

    if not client.is_active:
        run.status = "capped"
        run.note = "중지된 클라이언트"
        run.finished_at = utcnow()
        summary.status = "capped"
        summary.message = "중지된 클라이언트입니다."
        session.flush()
        return summary

    capped = False
    for adapter in adapters.values():
        if capped:
            break
        engine_failed = False
        for prompt in prompts:
            expected_out = 700 if not getattr(adapter, "is_mock", False) else 500
            reserved = estimate_prompt_cost(adapter.model, prompt, expected_out_tokens=expected_out)
            if max_cost_usd is not None:
                reserved = max(reserved, 0.0)
            decision = harness.check(client, reserved_usd=reserved, plan=plan)
            summary.decision = decision
            if not decision.allowed:
                capped = True
                summary.skipped_count += 1
                harness.commit(client, 0.0, skipped=True)
                break
            try:
                result = adapter.measure(prompt)
            except AdapterError as exc:
                engine_failed = True
                summary.errors.append(f"{adapter.engine}: {exc}")
                summary.skipped_count += 1
                harness.commit(client, 0.0, skipped=True)
                break  # 같은 엔진의 나머지 프롬프트도 실패할 가능성이 높다
            except Exception as exc:  # noqa: BLE001 - 측정 전체가 죽지 않도록 방어
                engine_failed = True
                summary.errors.append(f"{adapter.engine}: {type(exc).__name__}")
                summary.skipped_count += 1
                harness.commit(client, 0.0, skipped=True)
                break

            cost = estimate_cost(result.model, result.tokens_in, result.tokens_out)
            analysed = analyze_response(ctx, prompt, result, cost_usd=cost, measured_at=utcnow())
            measurement = Measurement(
                run_id=run.id,
                client_id=client.id,
                prompt_set_id=prompt_set.id,
                prompt=prompt,
                engine=analysed.engine,
                model=analysed.model,
                answer_text=analysed.answer_text,
                response_hash=analysed.response_hash,
                brand_mentioned=analysed.brand_mentioned,
                brand_rank=analysed.brand_rank,
                brand_mentions=analysed.brand_mentions,
                sentiment=analysed.sentiment,
                sentiment_score=analysed.sentiment_score,
                competitors=analysed.competitors,
                citations=analysed.citations,
                tokens_in=analysed.tokens_in,
                tokens_out=analysed.tokens_out,
                cost_usd=analysed.cost_usd,
                latency_ms=analysed.latency_ms,
                measured_at=analysed.measured_at,
                period=billing_period(analysed.measured_at),
            )
            session.add(measurement)
            session.flush()
            harness.commit(client, analysed.cost_usd, analysed.tokens_in, analysed.tokens_out)
            summary.answer_count += 1
            summary.cost_usd = round(summary.cost_usd + analysed.cost_usd, 6)
            summary.measurements.append(analysed)

    run.answer_count = summary.answer_count
    run.skipped_count = summary.skipped_count
    run.cost_usd = summary.cost_usd
    run.finished_at = utcnow()
    if summary.answer_count == 0 and capped:
        run.status = "capped"
        summary.status = "capped"
        run.note = summary.decision.message_ko() if summary.decision else "플랜 한도 도달"
    elif summary.answer_count == 0 and summary.errors:
        run.status = "error"
        summary.status = "error"
        run.note = summary.errors[0][:400]
    elif summary.skipped_count or summary.errors:
        run.status = "partial"
        summary.status = "partial"
        run.note = (summary.errors[0] if summary.errors else "일부 호출이 한도로 건너뛰었습니다.")[:400]
    else:
        run.status = "ok"
        summary.status = "ok"
    summary.message = run.note or "측정 완료"

    if prompt_set.schedule is not None:
        prompt_set.schedule.last_run_at = utcnow()
    session.flush()
    return summary


def latest_measurements(session: Session, client_id: int, limit: int = 200) -> list[Measurement]:
    return list(
        session.scalars(
            select(Measurement)
            .where(Measurement.client_id == client_id)
            .order_by(Measurement.measured_at.desc(), Measurement.id.desc())
            .limit(limit)
        ).all()
    )
