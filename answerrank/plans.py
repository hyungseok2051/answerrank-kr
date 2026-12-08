"""요금제와 원가 상한.

1차 결제 경로는 **Polar.sh USD 구독**이다. 사업자등록·국내 PG 없이도 판매 가능하도록
Polar(merchant of record)가 부가세/판매세를 처리한다. KRW 금액은 국내 대행사가
가격을 직관적으로 비교할 수 있게 보여주는 참고 표기이며, 결제는 USD로 이뤄진다.

원가 상한은 USD 매출 기준 마진 80% 이상이 되도록 고정한다(테스트로 강제).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    code: str
    name_ko: str
    name_en: str
    price_usd: int
    price_krw: int            # 참고 표기 (월 구독, USD 결제)
    max_clients: int
    max_prompts: int          # 클라이언트당 프롬프트 수
    max_prompts_total: int    # 계정 전체 프롬프트 수
    frequency_ko: str
    frequency_en: str
    runs_per_week: int
    monthly_call_cap: int     # 계정 전체 월 측정 호출(프롬프트×엔진) 상한
    monthly_cost_cap_usd: float
    engines: tuple[str, ...]
    api_access: bool
    white_label: bool
    features_ko: tuple[str, ...]
    features_en: tuple[str, ...]
    target_ko: str
    target_en: str
    popular: bool = False

    def margin_at_cap(self) -> float:
        """원가 상한을 100% 다 썼을 때의 마진율(0~1)."""
        if self.price_usd <= 0:
            return 0.0
        return round((self.price_usd - self.monthly_cost_cap_usd) / self.price_usd, 4)

    def name(self, lang: str = "ko") -> str:
        return self.name_en if lang == "en" else self.name_ko

    def features(self, lang: str = "ko") -> tuple[str, ...]:
        return self.features_en if lang == "en" else self.features_ko

    def frequency(self, lang: str = "ko") -> str:
        return self.frequency_en if lang == "en" else self.frequency_ko

    def target(self, lang: str = "ko") -> str:
        return self.target_en if lang == "en" else self.target_ko


PLANS: dict[str, Plan] = {
    "starter": Plan(
        code="starter",
        name_ko="스타터",
        name_en="Starter",
        price_usd=59,
        price_krw=79_000,
        max_clients=1,
        max_prompts=20,
        max_prompts_total=20,
        frequency_ko="주 1회",
        frequency_en="Weekly",
        runs_per_week=1,
        monthly_call_cap=120,
        monthly_cost_cap_usd=10.0,
        engines=("openai", "gemini"),
        api_access=False,
        white_label=True,
        features_ko=(
            "브랜드 1개 · 프롬프트 20개",
            "ChatGPT · Gemini 2개 엔진 측정",
            "주 1회 자동 측정 + 공유 리포트 링크",
            "화이트라벨 리포트(대행사 로고·PDF)",
            "인용 URL 증적 보관",
        ),
        features_en=(
            "1 brand · 20 prompts",
            "ChatGPT + Gemini measurement",
            "Weekly automated runs + shareable report",
            "White-label reports (your logo, print-PDF)",
            "Citation URL evidence archive",
        ),
        target_ko="프리랜서 마케터 · 1인 대행사",
        target_en="Freelance marketers · solo consultants",
    ),
    "agency": Plan(
        code="agency",
        name_ko="에이전시",
        name_en="Agency",
        price_usd=199,
        price_krw=299_000,
        max_clients=10,
        max_prompts=100,
        max_prompts_total=400,
        frequency_ko="주 2회",
        frequency_en="2× weekly",
        runs_per_week=2,
        monthly_call_cap=1_500,
        monthly_cost_cap_usd=38.0,
        engines=("openai", "gemini"),
        api_access=False,
        white_label=True,
        features_ko=(
            "클라이언트 10개 · 프롬프트 100개",
            "주 2회 자동 측정 + 주간 추이 그래프",
            "경쟁사 비교 · Share of Voice",
            "화이트라벨 리포트 + 공유 링크",
            "클라이언트별 원가/한도 대시보드",
        ),
        features_en=(
            "10 clients · 100 prompts",
            "2× weekly runs + trend charts",
            "Competitor comparison · Share of Voice",
            "White-label report + share links",
            "Per-client cost & credit dashboard",
        ),
        target_ko="직원 3~10명 SEO·GEO 대행사",
        target_en="3–10 person SEO/GEO agencies",
        popular=True,
    ),
    "pro": Plan(
        code="pro",
        name_ko="에이전시 프로",
        name_en="Agency Pro",
        price_usd=399,
        price_krw=590_000,
        max_clients=30,
        max_prompts=300,
        max_prompts_total=2_000,
        frequency_ko="매일",
        frequency_en="Daily",
        runs_per_week=7,
        monthly_call_cap=6_000,
        monthly_cost_cap_usd=75.0,
        engines=("openai", "gemini"),
        api_access=True,
        white_label=True,
        features_ko=(
            "클라이언트 30개 · 프롬프트 300개",
            "매일 자동 측정 (일간 변동 추적)",
            "REST API 접근 (CRM·리포트 자동화)",
            "화이트라벨 리포트 + 공유 링크",
            "인용률 · 감성 · 순위 전체 지표",
        ),
        features_en=(
            "30 clients · 300 prompts",
            "Daily automated runs",
            "REST API access (CRM / report automation)",
            "White-label report + share links",
            "Full metrics: citations, sentiment, rank",
        ),
        target_ko="직원 10~30명 · 병원/법률/세무 대행",
        target_en="10–30 person agencies (health, legal, tax)",
    ),
}


def get_plan(code: str) -> Plan:
    return PLANS.get(code, PLANS["starter"])


def plan_choices() -> list[Plan]:
    return [PLANS["starter"], PLANS["agency"], PLANS["pro"]]


MIN_MARGIN = 0.80
