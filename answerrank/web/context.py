"""템플릿 공통 컨텍스트."""
from __future__ import annotations

from typing import Any

from fastapi import Request

from ..config import Settings
from ..models import Agency
from ..plans import get_plan
from ..utils import utcnow
from .deps import current_agency, get_db  # noqa: F401  (재노출)


def base_context(request: Request, agency: Agency | None = None, **extra: Any) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    plan = get_plan(agency.plan_code) if agency else None
    configured = (settings.base_url or "").rstrip("/")
    public_base = configured + "/" if configured and "localhost" not in configured and "127.0.0.1" not in configured else str(request.base_url)
    ctx: dict[str, Any] = {
        "request": request,
        "public_base": public_base,
        "lang": request.state.lang,
        "csrf_token": getattr(request.state, "csrf", ""),
        "current_path": request.url.path,
        "agency": agency,
        "plan": plan,
        "year": utcnow().year,
        "is_authed": agency is not None,
        "mock_mode": settings.force_mock or not (settings.openai_api_key or settings.gemini_api_key),
        "polar_configured": bool(settings.polar_checkout_starter or settings.polar_checkout_agency or settings.polar_checkout_pro),
        "pg_configured": bool(settings.pg_checkout_url),
        "msg": request.query_params.get("msg", ""),
        "err": request.query_params.get("err", ""),
    }
    ctx.update(extra)
    return ctx
