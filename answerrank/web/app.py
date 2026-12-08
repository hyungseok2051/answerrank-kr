"""FastAPI 앱 팩토리."""
from __future__ import annotations

import time

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..config import Settings, get_settings
from ..db import init_db, make_engine, make_session_factory
from ..i18n import normalize_lang, translate
from ..security import new_csrf_token, read_payload, sign_payload
from ..utils import fmt_kst, utcnow
from . import STATIC_DIR
from .routes_api import router as api_router
from .routes_console import router as console_router
from .routes_public import router as public_router


def create_app(settings: Settings | None = None, database_url: str | None = None) -> FastAPI:
    settings = settings or get_settings()
    if database_url:
        settings = Settings(**{**settings.__dict__, "database_url": database_url})

    engine = make_engine(settings.database_url)
    init_db(engine)

    app = FastAPI(
        title=settings.app_name,
        version="0.9.0",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.middleware("http")
    async def language_and_csrf(request: Request, call_next):
        query_lang = request.query_params.get("lang")
        cookie_lang = request.cookies.get("ar_lang")
        request.state.lang = normalize_lang(query_lang or cookie_lang or "ko")

        payload = read_payload(request.cookies.get(settings.session_cookie), settings.secret_key)
        request.state.csrf = (payload or {}).get("csrf") or new_csrf_token()
        issued_guest = payload is None

        response = await call_next(request)

        if query_lang:
            response.set_cookie(
                "ar_lang",
                request.state.lang,
                max_age=60 * 60 * 24 * 180,
                httponly=False,
                samesite="lax",
                secure=settings.secure_cookies,
            )
        if issued_guest:
            already = any(
                settings.session_cookie in header for header in response.headers.getlist("set-cookie")
            )
            if not already:
                cookie = sign_payload({"csrf": request.state.csrf, "iat": int(time.time())}, settings.secret_key)
                response.set_cookie(
                    settings.session_cookie,
                    cookie,
                    max_age=60 * 60 * 24 * 14,
                    httponly=True,
                    samesite="lax",
                    secure=settings.secure_cookies,
                )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        return response

    app.include_router(public_router)
    app.include_router(console_router)
    app.include_router(api_router)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        lang = getattr(request.state, "lang", "ko")
        if request.url.path.startswith("/api/"):
            return JSONResponse({"ok": False, "status": exc.status_code, "detail": exc.detail}, status_code=exc.status_code)
        key = {404: "error.404", 403: "error.403", 402: "error.402", 500: "error.500"}.get(exc.status_code, "error.500")
        from .templating import render_template

        html = render_template(
            "error.html",
            lang=lang,
            code=exc.status_code,
            message=str(exc.detail) if exc.detail and not str(exc.detail).startswith("error.") else translate(lang, key),
            year=utcnow().year,
            csrf_token="",
            agency=None,
            plan=None,
            current_path=request.url.path,
            is_authed=False,
            mock_mode=False,
        )
        return HTMLResponse(html, status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):  # pragma: no cover - 방어용
        lang = getattr(request.state, "lang", "ko")
        if request.url.path.startswith("/api/"):
            return JSONResponse({"ok": False, "detail": "internal_error"}, status_code=500)
        from .templating import render_template

        html = render_template(
            "error.html",
            lang=lang,
            code=500,
            message=translate(lang, "error.500"),
            year=utcnow().year,
            csrf_token="",
            agency=None,
            plan=None,
            current_path=request.url.path,
            is_authed=False,
            mock_mode=False,
        )
        return HTMLResponse(html, status_code=500)

    @app.get("/healthz", include_in_schema=False)
    async def healthz():
        return {
            "ok": True,
            "app": settings.app_name,
            "env": settings.env,
            "mock_mode": settings.force_mock or not (settings.openai_api_key or settings.gemini_api_key),
            "time_kst": fmt_kst(utcnow(), "%Y-%m-%d %H:%M:%S"),
        }

    return app

