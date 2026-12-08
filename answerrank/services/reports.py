"""대행사 화이트라벨 리포트 생성 (HTML / 인쇄용 PDF).

- 브랜딩은 생성 시점의 대행사 정보를 스냅샷으로 저장한다(나중에 로고를 바꿔도 과거 리포트는 그대로).
- 측정 원문·해시를 그대로 넣어 검증 가능한 증적을 만든다.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analysis import compute_metrics, trend_series
from ..i18n import normalize_lang, translate
from ..models import Agency, Client, Measurement, Report
from ..utils import fmt_kst, new_token, to_kst, utcnow
from ..web.charts import bar_chart, line_chart, sentiment_bar
from ..web.templating import render_template


def select_measurements(
    session: Session,
    client_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[Measurement]:
    stmt = select(Measurement).where(Measurement.client_id == client_id)
    if start is not None:
        stmt = stmt.where(Measurement.measured_at >= start)
    if end is not None:
        stmt = stmt.where(Measurement.measured_at < end)
    stmt = stmt.order_by(Measurement.measured_at.desc(), Measurement.id.desc())
    return list(session.scalars(stmt).all())


def _branding(agency: Agency) -> dict[str, Any]:
    return {
        "name": agency.name,
        "logo_url": agency.logo_url or "",
        "brand_color": agency.brand_color or "#4F46E5",
        "website": agency.website or "",
        "contact_phone": agency.contact_phone or "",
        "admin_email": agency.admin_email,
        "report_footer": agency.report_footer or "",
        "hide_powered_by": bool(agency.hide_powered_by),
    }


def build_snapshot(
    client: Client,
    measurements: list[Measurement],
    period_start: datetime,
    period_end: datetime,
    lang: str = "ko",
) -> dict[str, Any]:
    lang = normalize_lang(lang)
    metrics = compute_metrics(measurements)
    rows = []
    for m in measurements:
        rows.append(
            {
                "prompt": m.prompt,
                "engine": m.engine,
                "model": m.model,
                "answer_text": m.answer_text,
                "response_hash": m.response_hash,
                "brand_mentioned": m.brand_mentioned,
                "brand_rank": m.brand_rank,
                "sentiment": m.sentiment,
                "competitors": m.competitors or [],
                "citations": m.citations or [],
                "measured_at": m.measured_at.isoformat(),
            }
        )
    return {
        "lang": lang,
        "client": {
            "name": client.name,
            "brand_name": client.brand_name,
            "domain": client.domain or "",
            "industry": client.industry or "",
            "competitors": client.competitors or [],
        },
        "period": {
            "start": period_start.isoformat(),
            "end": period_end.isoformat(),
            "start_label": fmt_kst(period_start, "%Y.%m.%d"),
            "end_label": fmt_kst(period_end - timedelta(seconds=1), "%Y.%m.%d"),
        },
        "generated_at": utcnow().isoformat(),
        "metrics": metrics,
        "trend": trend_series(measurements),
        "rows": rows,
    }


def create_report(
    session: Session,
    client: Client,
    period_start: datetime,
    period_end: datetime,
    lang: str = "ko",
    title: str | None = None,
) -> Report:
    lang = normalize_lang(lang)
    measurements = select_measurements(session, client.id, period_start, period_end)
    snapshot = build_snapshot(client, measurements, period_start, period_end, lang)
    report = Report(
        client_id=client.id,
        token=new_token(20),
        title=title or f"{client.brand_name} GEO Report",
        period_start=period_start,
        period_end=period_end,
        lang=lang,
        snapshot=snapshot,
        branding=_branding(client.agency),
    )
    session.add(report)
    session.flush()
    return report


def render_report_html(report: Report) -> str:
    lang = normalize_lang(report.lang)
    snapshot = report.snapshot or {}
    branding = report.branding or {}
    m = snapshot.get("metrics") or {}
    rows = snapshot.get("rows") or []
    trend = snapshot.get("trend") or []
    trend_points = [{"label": t.get("label", ""), "value": t.get("mention_rate", 0)} for t in trend]
    sov_points = [{"label": t.get("label", ""), "value": t.get("sov", 0)} for t in trend]
    engine_items = [
        {
            "label": ("ChatGPT" if e.get("engine") == "openai" else "Gemini" if e.get("engine") == "gemini" else str(e.get("engine"))),
            "value": e.get("mention_rate", 0),
            "note": f"{e.get('mention_rate', 0)}%",
        }
        for e in m.get("engines") or []
    ]
    competitor_items = [
        {"label": c.get("name", ""), "value": c.get("sov", 0), "note": f"{c.get('sov', 0)}%"}
        for c in m.get("competitors") or []
    ]
    return render_template(
        "report.html",
        lang=lang,
        t=lambda key, **kw: translate(lang, key, **kw),
        report=report,
        snapshot=snapshot,
        branding=branding,
        metrics=m,
        rows=rows,
        trend=trend,
        trend_points=trend_points,
        sov_points=sov_points,
        engine_items=engine_items,
        competitor_items=competitor_items,
        line_chart=line_chart,
        bar_chart=bar_chart,
        sentiment_bar=sentiment_bar,
        generated_label=fmt_kst(utcnow(), "%Y.%m.%d %H:%M KST"),
        period_label=f"{snapshot.get('period', {}).get('start_label', '-')} ~ {snapshot.get('period', {}).get('end_label', '-')}",
    )


def month_range(now: datetime | None = None) -> tuple[datetime, datetime]:
    """이번 달(KST) 1일 00:00 ~ 다음 달 1일 00:00 (naive UTC)."""
    from ..utils import billing_period, period_bounds

    return period_bounds(billing_period(now))
