"""대행사 콘솔 (로그인 필요): 대시보드 · 클라이언트 · 리포트 · 설정 · 청구."""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analysis import compute_metrics, trend_series
from ..i18n import translate
from ..models import Client, PromptSet, Report, Schedule, Usage
from ..plans import get_plan, plan_choices
from ..services.accounts import (
    AccountError,
    QuotaError,
    add_prompt_set,
    create_client,
    get_client_for_agency,
    rotate_api_key,
)
from ..services.credits import CreditHarness, prompt_count, plan_for
from ..services.reports import create_report, month_range, render_report_html, select_measurements
from ..services.runner import run_prompt_set
from ..utils import billing_period, fmt_kst, to_kst, utcnow
from .charts import bar_chart, line_chart, sentiment_bar
from .context import base_context
from .deps import current_agency, get_db, verify_csrf
from .templating import render_template

router = APIRouter()


def _auth(request: Request, db: Session):
    agency = current_agency(request, db)
    if agency is None:
        target = request.url.path
        response = RedirectResponse(f"/login?next={quote(target)}", status_code=303)
        return None, response
    return agency, None


def _background_run(app, client_id: int, prompt_set_id: int) -> None:
    """응답을 먼저 돌려주고 측정은 백그라운드에서 계속한다 (긴 프롬프트 세트용)."""
    session = app.state.session_factory()
    try:
        client = session.get(Client, client_id)
        prompt_set = session.get(PromptSet, prompt_set_id)
        if client and prompt_set:
            run_prompt_set(session, client, prompt_set, trigger="manual", settings=app.state.settings)
            session.commit()
    except Exception:  # noqa: BLE001 - 백그라운드 실패가 요청을 깨지 않게
        session.rollback()
    finally:
        session.close()


def _page(request: Request, name: str, agency, **extra) -> HTMLResponse:
    ctx = base_context(request, agency=agency)
    ctx.update(extra)
    return HTMLResponse(render_template(name, **ctx))


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    plan = get_plan(agency.plan_code)
    period = billing_period()
    clients = list(
        db.scalars(select(Client).where(Client.agency_id == agency.id).order_by(Client.id)).all()
    )
    since = utcnow() - timedelta(days=30)

    cards = []
    total_calls = 0
    total_cost = 0.0
    total_sov_nums: list[float] = []
    for client in clients:
        measurements = select_measurements(db, client.id, start=since)
        metrics = compute_metrics(measurements)
        usage = db.scalar(select(Usage).where(Usage.client_id == client.id, Usage.period == period))
        total_calls += usage.api_calls if usage else 0
        total_cost += usage.cost_usd if usage else 0.0
        if metrics["answer_count"]:
            total_sov_nums.append(metrics["sov"])
        next_run = None
        for ps in client.prompt_sets:
            if ps.schedule and ps.schedule.is_active and ps.schedule.next_run_at:
                if next_run is None or ps.schedule.next_run_at < next_run:
                    next_run = ps.schedule.next_run_at
        cards.append(
            {
                "client": client,
                "metrics": metrics,
                "last_measured": max((m.measured_at for m in measurements), default=None),
                "next_run": next_run,
                "calls": usage.api_calls if usage else 0,
                "cost": usage.cost_usd if usage else 0.0,
                "prompt_total": sum(len(ps.prompts or []) for ps in client.prompt_sets),
            }
        )

    recent_runs = []
    for client in clients:
        for run in sorted(client.runs, key=lambda r: r.started_at, reverse=True)[:2]:
            recent_runs.append((client, run))
    recent_runs.sort(key=lambda pair: pair[1].started_at, reverse=True)
    recent_runs = recent_runs[:8]

    recent_reports = list(
        db.scalars(
            select(Report)
            .join(Client, Report.client_id == Client.id)
            .where(Client.agency_id == agency.id)
            .order_by(Report.created_at.desc())
            .limit(5)
        ).all()
    )

    avg_sov = round(sum(total_sov_nums) / len(total_sov_nums), 1) if total_sov_nums else 0.0
    harness = CreditHarness(db, period)
    margin = 1 - (total_cost / plan.price_usd) if plan.price_usd else 0.0

    return _page(
        request,
        "dashboard.html",
        agency,
        cards=cards,
        plan=plan,
        period=period,
        total_calls=total_calls,
        total_cost=round(total_cost, 4),
        avg_sov=avg_sov,
        margin=round(margin, 4),
        margin_pct=round(margin * 100, 1),
        recent_runs=recent_runs,
        recent_reports=recent_reports,
        clients_used=len(clients),
        prompts_used=prompt_count(db, agency.id),
        cost_cap=plan.monthly_cost_cap_usd,
        calls_cap=plan.monthly_call_cap,
        usage_pct=round(min(100.0, total_cost / plan.monthly_cost_cap_usd * 100), 1)
        if plan.monthly_cost_cap_usd
        else 0.0,
        call_pct=round(min(100.0, total_calls / plan.monthly_call_cap * 100), 1) if plan.monthly_call_cap else 0.0,
        bar_chart=bar_chart,
        line_chart=line_chart,
        sentiment_bar=sentiment_bar,
    )


@router.get("/clients/new", response_class=HTMLResponse)
def new_client_page(request: Request, db: Session = Depends(get_db)):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    plan = get_plan(agency.plan_code)
    clients_used = len(
        db.scalars(select(Client.id).where(Client.agency_id == agency.id)).all()
    )
    return _page(request, "new_client.html", agency, plan=plan, clients_used=clients_used)


@router.post("/clients/new", response_class=HTMLResponse)
def new_client_submit(
    request: Request,
    name: str = Form(""),
    brand_name: str = Form(""),
    industry: str = Form(""),
    domain: str = Form(""),
    brand_aliases: str = Form(""),
    competitors: str = Form(""),
    prompts: str = Form(""),
    engines: list[str] = Form(default=["openai", "gemini"]),
    frequency: str = Form("weekly"),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    try:
        client = create_client(
            db,
            agency,
            name=name,
            brand_name=brand_name,
            industry=industry,
            domain=domain,
            brand_aliases=brand_aliases,
            competitors=competitors,
        )
        if prompts.strip():
            add_prompt_set(
                db, client, name="기본 세트" if request.state.lang == "ko" else "Default set",
                prompts=prompts, engines=engines, frequency=frequency,
            )
        db.commit()
    except QuotaError as exc:
        db.rollback()
        return RedirectResponse(f"/clients/new?err=quota.{exc.code}", status_code=303)
    except AccountError as exc:
        db.rollback()
        return RedirectResponse(f"/clients/new?err={quote(str(exc))}", status_code=303)
    return RedirectResponse(f"/clients/{client.id}?msg=client.added", status_code=303)


@router.get("/clients/{client_id}", response_class=HTMLResponse)
def client_detail(
    client_id: int,
    request: Request,
    period: str = "30",
    engine: str = "",
    db: Session = Depends(get_db),
):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    client = get_client_for_agency(db, agency.id, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="client_not_found")

    if period == "month":
        start, end = month_range()
    elif period == "all":
        start, end = None, None
    else:
        start, end = utcnow() - timedelta(days=30), None
    measurements = select_measurements(db, client.id, start=start, end=end)
    if engine in {"openai", "gemini", "mock"}:
        measurements = [m for m in measurements if m.engine == engine]
    metrics = compute_metrics(measurements)
    trend = trend_series(measurements)
    trend_points = [{"label": t["label"], "value": t["mention_rate"]} for t in trend]
    engine_items = [
        {
            "label": ("ChatGPT" if e["engine"] == "openai" else "Gemini" if e["engine"] == "gemini" else e["engine"]),
            "value": e["mention_rate"],
            "note": f"{e['mention_rate']}%",
        }
        for e in metrics["engines"]
    ]
    plan = plan_for(client)
    usage = db.scalar(
        select(Usage).where(Usage.client_id == client.id, Usage.period == billing_period())
    )

    assignments = [
        {
            "label": f"{m.prompt[:48]}{'…' if len(m.prompt) > 48 else ''} · {m.engine}",
            "value": 100.0 if m.brand_mentioned else 0.0,
            "note": ("O" if m.brand_mentioned else "X"),
            "color": "#10B981" if m.brand_mentioned else "#CBD5E1",
        }
        for m in measurements[:10]
    ]

    return _page(
        request,
        "client.html",
        agency,
        client=client,
        metrics=metrics,
        trend=trend,
        measurements=measurements[:40],
        measurements_total=len(measurements),
        period=period,
        engine=engine,
        plan=plan,
        usage=usage,
        line_chart=line_chart,
        bar_chart=bar_chart,
        sentiment_bar=sentiment_bar,
        assignments=assignments,
        trend_points=trend_points,
        engine_items=engine_items,
        next_run=min(
            (
                ps.schedule.next_run_at
                for ps in client.prompt_sets
                if ps.schedule and ps.schedule.is_active and ps.schedule.next_run_at
            ),
            default=None,
        ),
        latest_report=db.scalar(
            select(Report).where(Report.client_id == client.id).order_by(Report.created_at.desc())
        ),
    )


@router.post("/clients/{client_id}/prompt-sets", response_class=HTMLResponse)
def create_prompt_set(
    client_id: int,
    request: Request,
    name: str = Form(""),
    prompts: str = Form(""),
    engines: list[str] = Form(default=["openai", "gemini"]),
    frequency: str = Form("weekly"),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    client = get_client_for_agency(db, agency.id, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="client_not_found")
    try:
        add_prompt_set(db, client, name=name or "추가 세트", prompts=prompts, engines=engines, frequency=frequency)
        db.commit()
    except QuotaError as exc:
        db.rollback()
        return RedirectResponse(f"/clients/{client_id}?err=quota.{exc.code}", status_code=303)
    except AccountError as exc:
        db.rollback()
        return RedirectResponse(f"/clients/{client_id}?err={quote(str(exc))}", status_code=303)
    return RedirectResponse(f"/clients/{client_id}?msg=client.prompt_set_added", status_code=303)


@router.post("/clients/{client_id}/run", response_class=HTMLResponse)
def run_client(
    client_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    prompt_set_id: int = Form(0),
    background: str = Form("0"),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    client = get_client_for_agency(db, agency.id, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="client_not_found")
    if not client.prompt_sets:
        return RedirectResponse(f"/clients/{client_id}?err=client.no_prompts", status_code=303)
    prompt_set = next((ps for ps in client.prompt_sets if ps.id == prompt_set_id), client.prompt_sets[0])
    if background == "1":
        background_tasks.add_task(_background_run, request.app, client.id, prompt_set.id)
        return RedirectResponse(f"/clients/{client_id}?msg=client.run_started", status_code=303)
    summary = run_prompt_set(db, client, prompt_set, trigger="manual", settings=request.app.state.settings)
    db.commit()
    msg = {
        "ok": "client.run_done",
        "partial": "client.run_done",
        "capped": "client.run_capped",
        "error": "client.run_error",
    }.get(summary.status, "client.run_done")
    return RedirectResponse(f"/clients/{client_id}?msg={msg}", status_code=303)


@router.post("/clients/{client_id}/report", response_class=HTMLResponse)
def create_client_report(
    client_id: int,
    request: Request,
    period: str = Form("month"),
    lang: str = Form(""),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    client = get_client_for_agency(db, agency.id, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="client_not_found")
    if period == "30":
        end = utcnow() + timedelta(minutes=1)
        start = end - timedelta(days=30)
    else:
        start, end = month_range()
    report_lang = lang or agency.default_lang or request.state.lang
    report = create_report(db, client, start, end, lang=report_lang)
    db.commit()
    return RedirectResponse(f"/r/{report.token}", status_code=303)


@router.post("/clients/{client_id}/delete", response_class=HTMLResponse)
def delete_client(
    client_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    client = get_client_for_agency(db, agency.id, client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="client_not_found")
    db.delete(client)
    db.commit()
    return RedirectResponse("/dashboard?msg=client.deleted", status_code=303)


@router.get("/billing", response_class=HTMLResponse)
def billing(request: Request, db: Session = Depends(get_db)):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    plan = get_plan(agency.plan_code)
    period = billing_period()
    clients = list(db.scalars(select(Client).where(Client.agency_id == agency.id).order_by(Client.id)).all())
    rows = []
    total_cost = 0.0
    total_calls = 0
    for client in clients:
        usage = db.scalar(select(Usage).where(Usage.client_id == client.id, Usage.period == period))
        cost = usage.cost_usd if usage else 0.0
        calls = usage.api_calls if usage else 0
        total_cost += cost
        total_calls += calls
        rows.append({"client": client, "cost": cost, "calls": calls, "skipped": usage.skipped_calls if usage else 0})
    margin = round((plan.price_usd - total_cost) / plan.price_usd, 4) if plan.price_usd else 0.0
    return _page(
        request,
        "billing.html",
        agency,
        plan=plan,
        period=period,
        rows=rows,
        total_cost=round(total_cost, 4),
        total_calls=total_calls,
        margin=margin,
        plans=plan_choices(),
        bar_chart=bar_chart,
    )


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, db: Session = Depends(get_db)):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    return _page(request, "settings.html", agency, plans=plan_choices())


@router.post("/settings", response_class=HTMLResponse)
def settings_save(
    request: Request,
    name: str = Form(""),
    logo_url: str = Form(""),
    brand_color: str = Form("#4F46E5"),
    report_footer: str = Form(""),
    website: str = Form(""),
    contact_phone: str = Form(""),
    default_lang: str = Form("ko"),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    if name.strip():
        agency.name = name.strip()[:120]
    agency.logo_url = logo_url.strip()[:500] or None
    color = brand_color.strip()
    if color.startswith("#") and len(color) in {4, 7}:
        agency.brand_color = color
    agency.report_footer = report_footer.strip()[:500] or None
    agency.website = website.strip()[:300] or None
    agency.contact_phone = contact_phone.strip()[:50] or None
    agency.default_lang = "en" if default_lang == "en" else "ko"
    db.commit()
    return RedirectResponse("/settings?msg=settings.saved", status_code=303)


@router.post("/settings/api-key", response_class=HTMLResponse)
def settings_rotate_key(
    request: Request,
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    rotate_api_key(agency)
    db.commit()
    return RedirectResponse("/settings?msg=settings.saved", status_code=303)


@router.post("/settings/plan", response_class=HTMLResponse)
def settings_plan(
    request: Request,
    plan_code: str = Form("starter"),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    """데모/개발 환경에서만 플랜 전환 허용. 운영에서는 Polar 웹훅이 바꾼다."""
    agency, redirect = _auth(request, db)
    if redirect:
        return redirect
    settings = request.app.state.settings
    if settings.env == "production":
        return RedirectResponse("/settings?err=settings.plan_production", status_code=303)
    if plan_code in {"starter", "agency", "pro"}:
        agency.plan_code = plan_code
        db.commit()
    return RedirectResponse("/settings?msg=settings.plan_changed", status_code=303)
