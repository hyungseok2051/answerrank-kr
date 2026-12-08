"""REST API (Pro 플랜) · 내부 크론 · Polar 웹훅."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..analysis import compute_metrics
from ..config import Settings
from ..i18n import translate
from ..models import Agency, Client, Lead, Usage
from ..plans import get_plan
from ..security import constant_time_equals
from ..services.accounts import get_client_for_agency
from ..services.credits import CreditHarness
from ..services.reports import select_measurements
from ..services.runner import run_prompt_set
from ..services.schedule import tick
from ..utils import billing_period, utcnow
from .deps import get_db

router = APIRouter()


def _error(status: int, code: str, message: str | None = None) -> JSONResponse:
    return JSONResponse({"ok": False, "error": code, "message": message or code}, status_code=status)


def _api_agency(request: Request, db: Session) -> Agency:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="missing_api_key")
    token = header.split(" ", 1)[1].strip()
    agency = db.scalar(select(Agency).where(Agency.api_key == token))
    if agency is None:
        raise HTTPException(status_code=401, detail="invalid_api_key")
    if not get_plan(agency.plan_code).api_access:
        raise HTTPException(status_code=402, detail="api_requires_pro")
    return agency


def _client_payload(client: Client) -> dict[str, Any]:
    return {
        "id": client.id,
        "name": client.name,
        "brand_name": client.brand_name,
        "domain": client.domain,
        "industry": client.industry,
        "competitors": client.competitors,
        "active": client.is_active,
        "prompt_sets": [
            {
                "id": ps.id,
                "name": ps.name,
                "prompts": ps.prompts,
                "engines": ps.engines,
                "frequency": ps.frequency,
                "next_run_at": ps.schedule.next_run_at.isoformat() if ps.schedule and ps.schedule.next_run_at else None,
            }
            for ps in client.prompt_sets
        ],
    }


@router.get("/api/v1/me")
def api_me(request: Request, db: Session = Depends(get_db)):
    agency = _api_agency(request, db)
    plan = get_plan(agency.plan_code)
    return {
        "ok": True,
        "agency": {"id": agency.id, "name": agency.name, "email": agency.admin_email},
        "plan": {"code": plan.code, "price_usd": plan.price_usd, "call_cap": plan.monthly_call_cap},
        "period": billing_period(),
    }


@router.get("/api/v1/clients")
def api_clients(request: Request, db: Session = Depends(get_db)):
    agency = _api_agency(request, db)
    clients = db.scalars(select(Client).where(Client.agency_id == agency.id).order_by(Client.id)).all()
    return {"ok": True, "clients": [_client_payload(c) for c in clients]}


@router.get("/api/v1/clients/{client_id}/metrics")
def api_metrics(
    client_id: int,
    request: Request,
    days: int = 30,
    db: Session = Depends(get_db),
):
    agency = _api_agency(request, db)
    client = get_client_for_agency(db, agency.id, client_id)
    if client is None:
        return _error(404, "client_not_found")
    start = utcnow() - timedelta(days=max(1, min(days, 365)))
    measurements = select_measurements(db, client.id, start=start)
    return {
        "ok": True,
        "client": _client_payload(client),
        "period_days": days,
        "metrics": compute_metrics(measurements),
    }


@router.get("/api/v1/clients/{client_id}/measurements")
def api_measurements(
    client_id: int,
    request: Request,
    limit: int = 50,
    db: Session = Depends(get_db),
):
    agency = _api_agency(request, db)
    client = get_client_for_agency(db, agency.id, client_id)
    if client is None:
        return _error(404, "client_not_found")
    rows = select_measurements(db, client.id)[: max(1, min(limit, 200))]
    return {
        "ok": True,
        "measurements": [
            {
                "prompt": m.prompt,
                "engine": m.engine,
                "model": m.model,
                "answer_text": m.answer_text,
                "response_hash": m.response_hash,
                "brand_mentioned": m.brand_mentioned,
                "brand_rank": m.brand_rank,
                "sentiment": m.sentiment,
                "competitors": m.competitors,
                "citations": m.citations,
                "cost_usd": m.cost_usd,
                "measured_at": m.measured_at.isoformat(),
            }
            for m in rows
        ],
    }


@router.post("/api/v1/clients/{client_id}/run")
async def api_run(client_id: int, request: Request, db: Session = Depends(get_db)):
    agency = _api_agency(request, db)
    client = get_client_for_agency(db, agency.id, client_id)
    if client is None:
        return _error(404, "client_not_found")
    if not client.prompt_sets:
        return _error(400, "no_prompt_sets")
    try:
        body = await request.json()
    except (json.JSONDecodeError, ValueError):
        body = {}
    prompt_set_id = body.get("prompt_set_id") if isinstance(body, dict) else None
    prompt_set = next((ps for ps in client.prompt_sets if ps.id == prompt_set_id), client.prompt_sets[0])
    engines = body.get("engines") if isinstance(body, dict) and isinstance(body.get("engines"), list) else None
    summary = run_prompt_set(
        db, client, prompt_set, trigger="api", engines=engines, settings=request.app.state.settings
    )
    db.commit()
    return {
        "ok": summary.status in {"ok", "partial"},
        "status": summary.status,
        "answer_count": summary.answer_count,
        "skipped_count": summary.skipped_count,
        "cost_usd": summary.cost_usd,
        "errors": summary.errors,
        "remaining_calls": summary.decision.remaining_calls if summary.decision else None,
    }


@router.get("/api/v1/usage")
def api_usage(request: Request, db: Session = Depends(get_db)):
    agency = _api_agency(request, db)
    period = billing_period()
    clients = db.scalars(select(Client).where(Client.agency_id == agency.id)).all()
    rows = []
    for client in clients:
        usage = db.scalar(select(Usage).where(Usage.client_id == client.id, Usage.period == period))
        rows.append(
            {
                "client_id": client.id,
                "client": client.name,
                "calls": usage.api_calls if usage else 0,
                "cost_usd": usage.cost_usd if usage else 0.0,
            }
        )
    return {"ok": True, "period": period, "clients": rows}


@router.post("/api/internal/cron/tick")
def cron_tick(request: Request, db: Session = Depends(get_db)):
    settings: Settings = request.app.state.settings
    if not settings.cron_secret:
        return _error(503, "cron_not_configured")
    provided = request.headers.get("x-cron-secret") or request.query_params.get("secret")
    if not constant_time_equals(provided, settings.cron_secret):
        return _error(401, "cron_unauthorized")
    summaries = tick(db, settings=settings)
    db.commit()
    return {
        "ok": True,
        "runs": [
            {
                "run_id": s.run_id,
                "status": s.status,
                "answer_count": s.answer_count,
                "skipped_count": s.skipped_count,
                "cost_usd": s.cost_usd,
            }
            for s in summaries
        ],
    }


def _polar_key(secret: str) -> bytes:
    raw = secret
    for prefix in ("polar_whs_", "whsec_", "polar_"):
        if raw.startswith(prefix):
            raw = raw[len(prefix) :]
            break
    padding = "=" * (-len(raw) % 4)
    try:
        return base64.b64decode(raw + padding)
    except (binascii.Error, ValueError):
        return secret.encode("utf-8")


def verify_polar_signature(secret: str, body: bytes, msg_id: str, timestamp: str, signature_header: str) -> bool:
    if not secret or not signature_header:
        return False
    key = _polar_key(secret)
    signed = f"{msg_id}.{timestamp}.".encode("utf-8") + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode("ascii")
    for part in signature_header.split():
        candidate = part[3:] if part.startswith("v1,") else part
        if constant_time_equals(candidate, expected):
            return True
    return False


@router.post("/api/webhooks/polar")
async def polar_webhook(request: Request, db: Session = Depends(get_db)):
    settings: Settings = request.app.state.settings
    body = await request.body()
    if settings.env == "production" and not settings.polar_webhook_secret:
        return _error(503, "webhook_not_configured")
    if settings.polar_webhook_secret:
        ok = verify_polar_signature(
            settings.polar_webhook_secret,
            body,
            request.headers.get("webhook-id", ""),
            request.headers.get("webhook-timestamp", ""),
            request.headers.get("webhook-signature", ""),
        )
        if not ok:
            return _error(401, "invalid_signature")
    try:
        event = json.loads(body or b"{}")
    except json.JSONDecodeError:
        return _error(400, "invalid_json")

    event_type = str(event.get("type") or "")
    data = event.get("data") or {}
    customer = data.get("customer") if isinstance(data, dict) else {}
    email = ""
    if isinstance(customer, dict):
        email = str(customer.get("email") or "").lower()
    product = data.get("product") if isinstance(data, dict) else {}
    metadata = (product or {}).get("metadata") if isinstance(product, dict) else {}
    plan_code = ""
    if isinstance(metadata, dict):
        plan_code = str(metadata.get("plan") or metadata.get("plan_code") or "")
    if plan_code not in {"starter", "agency", "pro"}:
        name = str((product or {}).get("name") or "").lower() if isinstance(product, dict) else ""
        for code in ("pro", "agency", "starter"):
            if code in name:
                plan_code = code
                break

    agency = db.scalar(select(Agency).where(Agency.admin_email == email)) if email else None
    if agency and plan_code and event_type.startswith("subscription."):
        if event_type in {"subscription.created", "subscription.active", "subscription.updated"}:
            agency.plan_code = plan_code
        elif event_type in {"subscription.canceled", "subscription.revoked"}:
            agency.plan_code = "starter"
    if email:
        db.add(Lead(email=email, plan_code=plan_code or None, source=f"polar:{event_type}"))
    db.commit()
    return JSONResponse({"ok": True, "matched_agency": bool(agency), "plan_code": plan_code})
