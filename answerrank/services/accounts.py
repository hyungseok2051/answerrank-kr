"""계정 · 클라이언트 · 프롬프트 세트 생성과 쿼터 검사."""
from __future__ import annotations

import re
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Agency, Client, Lead, PromptSet, Schedule
from ..plans import Plan, get_plan
from ..security import hash_password, verify_password
from ..utils import new_token, slugify_ko, utcnow
from .credits import client_count, prompt_count
from .schedule import compute_next_run

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(ValueError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


class QuotaError(AccountError):
    pass


def create_agency(
    session: Session,
    name: str,
    email: str,
    password: str,
    plan_code: str = "starter",
    lang: str = "ko",
) -> Agency:
    name = (name or "").strip()
    email = (email or "").strip().lower()
    if not name:
        raise AccountError("name_required", "대행사 이름을 입력하세요.")
    if not EMAIL_RE.match(email):
        raise AccountError("email_invalid", "올바른 이메일을 입력하세요.")
    if len(password or "") < 8:
        raise AccountError("weak_password", "비밀번호는 8자 이상이어야 합니다.")
    if session.scalar(select(Agency).where(Agency.admin_email == email)):
        raise AccountError("email_exists", "이미 등록된 이메일입니다.")

    base_slug = slugify_ko(name)
    slug = base_slug
    while session.scalar(select(Agency).where(Agency.slug == slug)):
        slug = f"{base_slug}-{new_token(3).lower()[:4]}"

    agency = Agency(
        name=name,
        slug=slug,
        admin_email=email,
        password_hash=hash_password(password),
        plan_code=plan_code if plan_code in {"starter", "agency", "pro"} else "starter",
        default_lang="en" if lang == "en" else "ko",
    )
    session.add(agency)
    session.flush()
    return agency


def apply_pending_polar_plan(session: Session, agency: Agency) -> str | None:
    """결제(Polar) 후 계정을 만든 경우, 같은 이메일의 리드에 기록된 플랜을 적용한다."""
    lead = session.scalar(
        select(Lead)
        .where(
            Lead.email == agency.admin_email,
            Lead.plan_code.is_not(None),
            Lead.source.like("polar:%"),
        )
        .order_by(Lead.created_at.desc())
    )
    if lead and lead.plan_code in {"starter", "agency", "pro"}:
        agency.plan_code = lead.plan_code
        return lead.plan_code
    return None


def authenticate(session: Session, email: str, password: str) -> Agency | None:
    agency = session.scalar(select(Agency).where(Agency.admin_email == (email or "").strip().lower()))
    if agency and verify_password(password, agency.password_hash):
        return agency
    return None


def get_client_for_agency(session: Session, agency_id: int, client_id: int) -> Client | None:
    """멀티테넌트 격리의 단일 통로: 반드시 agency_id 로 스코프한다."""
    return session.scalar(select(Client).where(Client.id == client_id, Client.agency_id == agency_id))


def get_prompt_set_for_agency(session: Session, agency_id: int, prompt_set_id: int) -> PromptSet | None:
    return session.scalar(
        select(PromptSet)
        .join(Client, PromptSet.client_id == Client.id)
        .where(PromptSet.id == prompt_set_id, Client.agency_id == agency_id)
    )


def parse_competitors(raw: str | Iterable[Any]) -> list[dict[str, Any]]:
    if not isinstance(raw, str):
        out = []
        for item in raw:
            if isinstance(item, dict) and item.get("name"):
                out.append({"name": str(item["name"]).strip(), "aliases": list(item.get("aliases") or []), "domain": item.get("domain") or ""})
            elif isinstance(item, str) and item.strip():
                out.append({"name": item.strip(), "aliases": [], "domain": ""})
        return out
    out = []
    for part in re.split(r"[,\n]", raw or ""):
        name = part.strip()
        if name and all(name != c["name"] for c in out):
            out.append({"name": name, "aliases": [], "domain": ""})
    return out


def parse_aliases(raw: str | Iterable[str]) -> list[str]:
    if not isinstance(raw, str):
        return [str(x).strip() for x in raw if str(x).strip()]
    return [p.strip() for p in re.split(r"[,\n]", raw or "") if p.strip()]


def parse_prompts(raw: str | Iterable[str]) -> list[str]:
    if not isinstance(raw, str):
        items = [str(x).strip() for x in raw]
    else:
        items = [line.strip(" -*\t") for line in (raw or "").splitlines()]
    out: list[str] = []
    for item in items:
        if item and item not in out:
            out.append(item[:500])
    return out


def plan_quota_errors(session: Session, agency: Agency) -> dict[str, Any]:
    plan = get_plan(agency.plan_code)
    used_clients = client_count(session, agency.id)
    used_prompts = prompt_count(session, agency.id)
    return {
        "plan": plan,
        "clients_used": used_clients,
        "clients_cap": plan.max_clients,
        "prompts_used": used_prompts,
        "prompts_cap": plan.max_prompts_total,
        "can_add_client": used_clients < plan.max_clients,
    }


def create_client(
    session: Session,
    agency: Agency,
    name: str,
    brand_name: str,
    industry: str | None = None,
    domain: str | None = None,
    brand_aliases: str | Iterable[str] | None = None,
    competitors: str | Iterable[Any] | None = None,
) -> Client:
    plan = get_plan(agency.plan_code)
    used = client_count(session, agency.id)
    if used >= plan.max_clients:
        raise QuotaError(
            "client_limit",
            f"{plan.name_ko} 플랜은 클라이언트 {plan.max_clients}개까지입니다. 플랜을 업그레이드하세요.",
        )
    name = (name or "").strip() or (brand_name or "").strip()
    brand_name = (brand_name or "").strip() or name
    if not name or not brand_name:
        raise AccountError("name_required", "클라이언트/브랜드 이름을 입력하세요.")
    if session.scalar(select(Client).where(Client.agency_id == agency.id, Client.name == name)):
        raise AccountError("client_exists", "같은 이름의 클라이언트가 이미 있습니다.")
    client = Client(
        agency_id=agency.id,
        name=name[:120],
        brand_name=brand_name[:120],
        brand_aliases=parse_aliases(brand_aliases or []),
        domain=(domain or "").strip().lower() or None,
        industry=(industry or "").strip() or None,
        competitors=parse_competitors(competitors or []),
    )
    session.add(client)
    session.flush()
    return client


def add_prompt_set(
    session: Session,
    client: Client,
    name: str,
    prompts: str | Iterable[str],
    engines: list[str] | None = None,
    frequency: str = "weekly",
    start_hour_kst: int = 9,
    weekday: int = 0,
) -> PromptSet:
    plan = get_plan(client.agency.plan_code)
    parsed = parse_prompts(prompts)
    if not parsed:
        raise AccountError("prompts_required", "측정할 질문을 1개 이상 입력하세요.")
    existing_client = sum(len(ps.prompts or []) for ps in client.prompt_sets or [])
    if existing_client + len(parsed) > plan.max_prompts:
        raise QuotaError(
            "prompt_limit",
            f"{plan.name_ko} 플랜은 클라이언트당 프롬프트 {plan.max_prompts}개까지입니다.",
        )
    if prompt_count(session, client.agency_id) + len(parsed) > plan.max_prompts_total:
        raise QuotaError(
            "prompt_total_limit",
            f"{plan.name_ko} 플랜은 계정 전체 프롬프트 {plan.max_prompts_total}개까지입니다.",
        )
    chosen_engines = [e for e in (engines or ["openai", "gemini"]) if e in {"openai", "gemini"}]
    if not chosen_engines:
        chosen_engines = ["openai", "gemini"]
    frequency = frequency if frequency in {"weekly", "daily"} else "weekly"
    if plan.code == "starter" and frequency == "daily":
        frequency = "weekly"
    ps = PromptSet(
        client_id=client.id,
        name=(name or "기본 세트").strip()[:120],
        prompts=parsed,
        engines=chosen_engines,
        frequency=frequency,
    )
    session.add(ps)
    session.flush()
    schedule = Schedule(
        prompt_set_id=ps.id,
        frequency=frequency,
        weekday=weekday if frequency == "weekly" else 0,
        hour_kst=start_hour_kst,
        next_run_at=compute_next_run(frequency, weekday, start_hour_kst),
    )
    session.add(schedule)
    session.flush()
    return ps


def record_lead(
    session: Session,
    email: str,
    agency_name: str | None = None,
    plan_code: str | None = None,
    source: str = "pricing",
    note: str | None = None,
) -> Lead:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise AccountError("email_invalid", "올바른 이메일을 입력하세요.")
    lead = Lead(email=email, agency_name=(agency_name or "").strip() or None, plan_code=plan_code, source=source, note=note)
    session.add(lead)
    session.flush()
    return lead


def rotate_api_key(agency: Agency) -> str:
    agency.api_key = new_token(24)
    return agency.api_key


def touch_trial(agency: Agency) -> None:
    if agency.trial_ends_at is None:
        agency.trial_ends_at = utcnow()
