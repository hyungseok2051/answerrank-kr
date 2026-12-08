"""공개 라우트: 랜딩 · 요금제 · 무료 진단 · 리포트 공유 · 인증 · 체크아웃 훅."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..i18n import normalize_lang, translate
from ..models import FreeCheck, Report
from ..plans import get_plan, plan_choices
from ..services.accounts import AccountError, apply_pending_polar_plan, authenticate, create_agency, record_lead
from ..services.freecheck import FreeCheckError, run_free_check
from ..services.reports import render_report_html
from .context import base_context
from .deps import get_db, login_cookie_value, verify_csrf
from .templating import render_template

router = APIRouter()


def _redirect(url: str, msg: str | None = None, err: str | None = None) -> RedirectResponse:
    params = []
    if msg:
        params.append(f"msg={msg}")
    if err:
        params.append(f"err={err}")
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{'&'.join(params)}"
    return RedirectResponse(url, status_code=303)


def _is_safe_next(value: str | None) -> bool:
    return bool(value) and value.startswith("/") and not value.startswith("//")


@router.get("/", response_class=HTMLResponse)
def landing(request: Request, db: Session = Depends(get_db)):
    ctx = base_context(request)
    return HTMLResponse(
        render_template("landing.html", **ctx, plans=plan_choices())
    )


@router.get("/pricing", response_class=HTMLResponse)
def pricing(request: Request):
    ctx = base_context(request)
    return HTMLResponse(render_template("pricing.html", **ctx, plans=plan_choices()))


@router.get("/free-check", response_class=HTMLResponse)
def free_check_form(request: Request):
    ctx = base_context(request)
    return HTMLResponse(render_template("free_check.html", **ctx, form={}))


@router.post("/free-check", response_class=HTMLResponse)
def free_check_submit(
    request: Request,
    brand: str = Form(""),
    category: str = Form(""),
    domain: str = Form(""),
    email: str = Form(""),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    lang = request.state.lang
    settings = request.app.state.settings
    ctx = base_context(request)
    form = {"brand": brand, "category": category, "domain": domain, "email": email}
    try:
        record = run_free_check(
            db,
            brand=brand,
            category=category,
            domain=domain,
            email=email,
            lang=lang,
            settings=settings,
            ip=request.client.host if request.client else None,
        )
        db.commit()
    except FreeCheckError as exc:
        key = "free.rate_limited" if exc.code == "rate_limited" else "free.error"
        return HTMLResponse(
            render_template(
                "free_check.html", **ctx, form=form, error=translate(lang, key)
            ),
            status_code=429 if exc.code == "rate_limited" else 400,
        )
    return _redirect(f"/free-check/r/{record.token}")


@router.get("/free-check/r/{token}", response_class=HTMLResponse)
def free_check_result(token: str, request: Request, db: Session = Depends(get_db)):
    record = db.scalar(select(FreeCheck).where(FreeCheck.token == token))
    if not record:
        raise HTTPException(status_code=404, detail="report_not_found")
    ctx = base_context(request)
    ctx.update({"free": record, "result": record.result or {}, "plans": plan_choices()})
    return HTMLResponse(render_template("free_check_result.html", **ctx))


@router.get("/r/{token}", response_class=HTMLResponse)
def public_report(token: str, request: Request, db: Session = Depends(get_db)):
    report = db.scalar(select(Report).where(Report.token == token))
    if not report:
        raise HTTPException(status_code=404, detail="report_not_found")
    return HTMLResponse(render_report_html(report))


@router.get("/checkout/{plan_code}", response_class=HTMLResponse)
def checkout_page(plan_code: str, request: Request):
    plan = get_plan(plan_code)
    if plan.code != plan_code:
        raise HTTPException(status_code=404, detail="plan_not_found")
    ctx = base_context(request)
    settings = request.app.state.settings
    polar_url = {
        "starter": settings.polar_checkout_starter,
        "agency": settings.polar_checkout_agency,
        "pro": settings.polar_checkout_pro,
    }.get(plan.code, "")
    ctx = base_context(request)
    ctx.update({"plan": plan, "polar_url": polar_url})
    return HTMLResponse(render_template("checkout.html", **ctx))


@router.post("/checkout/{plan_code}", response_class=HTMLResponse)
def checkout_submit(
    plan_code: str,
    request: Request,
    email: str = Form(""),
    agency_name: str = Form(""),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    plan = get_plan(plan_code)
    if plan.code != plan_code:
        raise HTTPException(status_code=404, detail="plan_not_found")
    settings = request.app.state.settings
    try:
        record_lead(db, email=email, agency_name=agency_name, plan_code=plan.code, source="checkout")
        db.commit()
    except AccountError as exc:
        ctx = base_context(request)
        ctx.update({
            "plan": plan,
            "polar_url": "",
            "error": translate(request.state.lang, "auth.invalid") if exc.code == "email_invalid" else str(exc),
            "form": {"email": email, "agency_name": agency_name},
        })
        return HTMLResponse(render_template("checkout.html", **ctx), status_code=400)
    polar_url = {
        "starter": settings.polar_checkout_starter,
        "agency": settings.polar_checkout_agency,
        "pro": settings.polar_checkout_pro,
    }.get(plan.code, "")
    if polar_url:
        from urllib.parse import quote

        sep = "&" if "?" in polar_url else "?"
        url = f"{polar_url}{sep}customer_email={quote(email.strip().lower())}"
        return RedirectResponse(url, status_code=303)
    return _redirect("/pricing", msg="checkout.lead_done")


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/dashboard"):
    ctx = base_context(request)
    return HTMLResponse(render_template("login.html", **ctx, next=next if _is_safe_next(next) else "/dashboard"))


@router.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    email: str = Form(""),
    password: str = Form(""),
    next: str = Form("/dashboard"),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    agency = authenticate(db, email, password)
    lang = request.state.lang
    if not agency:
        ctx = base_context(request)
        return HTMLResponse(
            render_template("login.html", **ctx, error=translate(lang, "auth.invalid"), next=next, email=email),
            status_code=401,
        )
    settings = request.app.state.settings
    cookie, _csrf = login_cookie_value(agency, settings.secret_key)
    response = _redirect(next if _is_safe_next(next) else "/dashboard")
    response.set_cookie(
        settings.session_cookie,
        cookie,
        max_age=60 * 60 * 24 * 14,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
    )
    return response


@router.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    ctx = base_context(request)
    return HTMLResponse(render_template("signup.html", **ctx, plans=plan_choices()))


@router.post("/signup", response_class=HTMLResponse)
def signup_submit(
    request: Request,
    agency_name: str = Form(""),
    email: str = Form(""),
    password: str = Form(""),
    db: Session = Depends(get_db),
    _: None = Depends(verify_csrf),
):
    lang = request.state.lang
    settings = request.app.state.settings
    try:
        agency = create_agency(db, agency_name, email, password, lang=lang)
        apply_pending_polar_plan(db, agency)
        db.commit()
    except AccountError as exc:
        key = {"email_exists": "auth.exists", "weak_password": "auth.weak"}.get(exc.code, "auth.invalid")
        ctx = base_context(request)
        return HTMLResponse(
            render_template(
                "signup.html",
                **ctx,
                plans=plan_choices(),
                error=translate(lang, key),
                form={"agency_name": agency_name, "email": email},
            ),
            status_code=400,
        )
    cookie, _csrf = login_cookie_value(agency, settings.secret_key)
    response = _redirect("/dashboard", msg="auth.welcome")
    response.set_cookie(
        settings.session_cookie,
        cookie,
        max_age=60 * 60 * 24 * 14,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
    )
    return response


@router.post("/logout")
def logout(request: Request, _: None = Depends(verify_csrf)):
    settings = request.app.state.settings
    response = _redirect("/", msg="auth.logged_out")
    response.delete_cookie(settings.session_cookie)
    return response


@router.get("/lang/{code}")
def switch_lang(code: str, request: Request, next: str = "/"):
    lang = normalize_lang(code)
    target = next if _is_safe_next(next) else "/"
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(
        "ar_lang",
        lang,
        max_age=60 * 60 * 24 * 180,
        httponly=False,
        samesite="lax",
        secure=request.app.state.settings.secure_cookies,
    )
    return response


@router.get("/robots.txt", response_class=PlainTextResponse, include_in_schema=False)
def robots():
    return PlainTextResponse("User-agent: *\nAllow: /\nDisallow: /dashboard\nDisallow: /clients\nDisallow: /r/\n")


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    return RedirectResponse("/static/favicon.svg")
