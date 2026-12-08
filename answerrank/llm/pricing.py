"""모델별 토큰 단가(USD / 1M tokens)와 비용 계산.

공개 단가표 기준. 측정 전 예약 비용(pre-flight)과 측정 후 실제 비용을 모두 계산해
크레딧 하네스가 원가 상한을 넘지 않도록 강제한다.
"""
from __future__ import annotations

MODEL_PRICING: dict[str, tuple[float, float]] = {
    # model: (input $/1M, output $/1M)
    "gpt-5-mini": (0.25, 2.00),
    "gpt-5": (1.25, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o-mini": (0.15, 0.60),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    # 신규 기본 모델. 공개 단가 확인 전까지는 보수적으로(높게) 잡아 원가 상한을 안전하게 유지한다.
    "gemini-3.5-flash-lite": (0.50, 2.00),
    "demo-openai": (0.0, 0.0),
    "demo-gemini": (0.0, 0.0),
    "mock-deterministic": (0.0, 0.0),
}

DEFAULT_PRICING = (0.50, 2.00)


def price_for(model: str) -> tuple[float, float]:
    return MODEL_PRICING.get(model, DEFAULT_PRICING)


def estimate_cost(model: str, tokens_in: int, tokens_out: int) -> float:
    p_in, p_out = price_for(model)
    cost = (max(tokens_in, 0) * p_in + max(tokens_out, 0) * p_out) / 1_000_000
    return round(cost, 6)


def estimate_prompt_cost(model: str, prompt: str, expected_out_tokens: int = 500) -> float:
    """측정 전 보수적 예약 비용. 입력은 문자/2.5 토큰으로 추정한다."""
    est_in = max(int(len(prompt) / 2.5), 1) + 120
    return estimate_cost(model, est_in, expected_out_tokens)
