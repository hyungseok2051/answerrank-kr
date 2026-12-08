"""크레딧 · 원가 상한 하네스.

측정 1회(프롬프트 × 엔진)를 실행하기 전에
  ① 플랜의 월 호출 상한 ② 플랜의 월 원가 상한(USD) ③ 클라이언트 활성 상태
를 확인하고, 통과할 때만 API를 호출한다. 호출 후 실제 토큰 사용량으로 원가를 누적한다.

원가 상한은 요금제별로 고정되어 있어 어떤 달에 얼마를 쓰든 마진이 80% 아래로
내려가지 않는다(plans.margin_at_cap, 테스트로 강제).
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Agency, Client, PromptSet, Usage
from ..plans import Plan, get_plan
from ..utils import billing_period


@dataclass
class CreditDecision:
    allowed: bool
    reason: str = "ok"
    calls_used: int = 0
    calls_cap: int = 0
    cost_used: float = 0.0
    cost_cap: float = 0.0
    reserved_usd: float = 0.0

    @property
    def remaining_calls(self) -> int:
        return max(self.calls_cap - self.calls_used, 0)

    @property
    def remaining_usd(self) -> float:
        return max(round(self.cost_cap - self.cost_used - self.reserved_usd, 6), 0.0)

    def message_ko(self) -> str:
        return {
            "ok": "실행 가능",
            "monthly_call_cap": f"월 측정 호출 한도({self.calls_cap}회)에 도달했습니다.",
            "monthly_cost_cap": f"월 원가 상한(${self.cost_cap:.0f})에 도달했습니다.",
            "client_inactive": "중지된 클라이언트입니다.",
            "client_paused": "일시중지된 클라이언트입니다.",
        }.get(self.reason, self.reason)


def plan_for(client: Client) -> Plan:
    return get_plan(client.agency.plan_code if client.agency else "starter")


def client_count(session: Session, agency_id: int) -> int:
    return int(session.scalar(select(func.count(Client.id)).where(Client.agency_id == agency_id)) or 0)


def prompt_count(session: Session, agency_id: int) -> int:
    rows = session.scalars(
        select(PromptSet).join(Client, PromptSet.client_id == Client.id).where(Client.agency_id == agency_id)
    ).all()
    total = 0
    for ps in rows:
        total += len(ps.prompts or [])
    return total


def prompts_in_client(client: Client) -> int:
    return sum(len(ps.prompts or []) for ps in client.prompt_sets or [])


def agency_usage(session: Session, agency_id: int, period: str) -> tuple[int, float]:
    """대행사 전체(모든 클라이언트)의 해당 월 호출 수와 원가 합계."""
    calls, cost = session.execute(
        select(
            func.coalesce(func.sum(Usage.api_calls), 0),
            func.coalesce(func.sum(Usage.cost_usd), 0.0),
        )
        .join(Client, Usage.client_id == Client.id)
        .where(Client.agency_id == agency_id, Usage.period == period)
    ).one()
    return int(calls or 0), float(cost or 0.0)


class CreditHarness:
    def __init__(self, session: Session, period: str | None = None) -> None:
        self.session = session
        self.period = period or billing_period()

    def get_usage(self, client: Client, create: bool = False) -> Usage | None:
        usage = self.session.scalar(
            select(Usage).where(Usage.client_id == client.id, Usage.period == self.period)
        )
        if usage is None and create:
            usage = Usage(client_id=client.id, period=self.period)
            self.session.add(usage)
            self.session.flush()
        return usage

    def check(self, client: Client, reserved_usd: float = 0.0, plan: Plan | None = None) -> CreditDecision:
        plan = plan or plan_for(client)
        # 상한은 '클라이언트별'이 아니라 '대행사 계정 전체'에 적용한다.
        # (클라이언트 10곳 × 개별 상한이면 매출보다 원가가 커져 마진이 깨진다.)
        calls_used, cost_used = agency_usage(self.session, client.agency_id, self.period)

        decision = CreditDecision(
            allowed=True,
            calls_used=calls_used,
            calls_cap=plan.monthly_call_cap,
            cost_used=round(cost_used, 6),
            cost_cap=plan.monthly_cost_cap_usd,
            reserved_usd=reserved_usd,
        )
        if not client.is_active:
            decision.allowed = False
            decision.reason = "client_inactive"
            return decision
        if calls_used >= plan.monthly_call_cap:
            decision.allowed = False
            decision.reason = "monthly_call_cap"
            return decision
        if round(cost_used + reserved_usd, 6) > plan.monthly_cost_cap_usd:
            decision.allowed = False
            decision.reason = "monthly_cost_cap"
            return decision
        return decision

    def commit(
        self,
        client: Client,
        cost_usd: float,
        tokens_in: int = 0,
        tokens_out: int = 0,
        skipped: bool = False,
    ) -> Usage:
        usage = self.get_usage(client, create=True)
        assert usage is not None
        if skipped:
            usage.skipped_calls += 1
        else:
            usage.api_calls += 1
            usage.tokens_in += max(int(tokens_in), 0)
            usage.tokens_out += max(int(tokens_out), 0)
            usage.cost_usd = round(usage.cost_usd + max(cost_usd, 0.0), 6)
        self.session.flush()
        return usage

    def margin(self, client: Client, plan: Plan | None = None) -> float:
        plan = plan or plan_for(client)
        usage = self.get_usage(client)
        cost = usage.cost_usd if usage else 0.0
        if plan.price_usd <= 0:
            return 0.0
        return round((plan.price_usd - cost) / plan.price_usd, 4)


def monthly_cap_summary(agency: Agency, period: str | None = None) -> dict:
    """대행사 전체(모든 클라이언트)의 이번 달 사용량 합계."""
    plan = get_plan(agency.plan_code)
    period = period or billing_period()
    return {
        "period": period,
        "calls_cap": plan.monthly_call_cap,
        "cost_cap": plan.monthly_cost_cap_usd,
        "monthly_price_usd": plan.price_usd,
    }
