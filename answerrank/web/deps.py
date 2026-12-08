"""의존성: 요청별 DB 세션, 로그인 대행사, 언어, CSRF."""
from __future__ import annotations

from typing import Generator

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from ..config import Settings
from ..i18n import translate
from ..models import Agency
from ..security import constant_time_equals, new_csrf_token, read_payload


def get_db(request: Request) -> Generator[Session, None, None]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_lang(request: Request) -> str:
    return request.state.lang


def session_payload(request: Request) -> dict | None:
    settings = get_settings(request)
    return read_payload(request.cookies.get(settings.session_cookie), settings.secret_key)


def current_agency(request: Request, db: Session) -> Agency | None:
    payload = session_payload(request)
    if not payload:
        return None
    agency_id = payload.get("agency_id")
    if not isinstance(agency_id, int):
        return None
    return db.get(Agency, agency_id)


def csrf_token(request: Request, db: Session | None = None) -> str:
    payload = session_payload(request)
    return (payload or {}).get("csrf") or ""


def login_cookie_value(agency: Agency, secret: str) -> tuple[str, str]:
    """(cookie_value, csrf_token)"""
    csrf = new_csrf_token()
    from ..security import sign_payload
    import time

    return sign_payload({"agency_id": agency.id, "csrf": csrf, "iat": int(time.time())}, secret), csrf


async def verify_csrf(request: Request) -> None:
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        return  # API는 Bearer 인증을 쓴다
    form = await request.form()
    token = str(form.get("csrf_token") or "")
    payload = session_payload(request)
    if not payload or not constant_time_equals(token, payload.get("csrf")):
        raise HTTPException(status_code=400, detail=translate(request.state.lang, "error.csrf"))
