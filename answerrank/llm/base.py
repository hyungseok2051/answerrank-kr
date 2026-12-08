"""LLM 측정 어댑터 공통 인터페이스.

측정은 '사용자가 실제로 AI에 질문하는 것'과 같은 형태로 공식 API에 프롬프트를 보내고
응답 원문을 그대로 저장하는 방식이다. 스크래핑·비공식 계정·자동 게시는 없다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from ..config import Settings


@dataclass
class BrandContext:
    brand: str
    aliases: list[str] = field(default_factory=list)
    competitors: list[dict[str, Any]] = field(default_factory=list)
    domain: str | None = None

    def all_brand_names(self) -> list[str]:
        names: list[str] = []
        for name in [self.brand, *self.aliases]:
            name = (name or "").strip()
            if name and name not in names:
                names.append(name)
        return names

    def competitor_names(self) -> list[str]:
        names: list[str] = []
        for comp in self.competitors or []:
            if isinstance(comp, str):
                name = comp.strip()
            else:
                name = str(comp.get("name", "")).strip()
            if name and name not in names:
                names.append(name)
        return names

    def competitor_domains(self) -> list[str]:
        out: list[str] = []
        for comp in self.competitors or []:
            if isinstance(comp, dict):
                dom = str(comp.get("domain") or "").strip()
                if dom:
                    out.append(dom)
        return out


@dataclass
class LLMResult:
    text: str
    engine: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_ms: int
    meta: dict[str, Any] = field(default_factory=dict)  # 그라운딩/애노테이션 인용 등


class AdapterError(RuntimeError):
    """API 키 없음, 호출 실패, 응답 파싱 실패 등 측정 불가 상황."""


@runtime_checkable
class LLMAdapter(Protocol):
    engine: str
    model: str

    @property
    def is_mock(self) -> bool: ...

    def available(self) -> bool: ...

    def measure(self, prompt: str) -> LLMResult: ...


ENGINE_LABELS = {"openai": "ChatGPT", "gemini": "Gemini", "mock": "Demo"}


def engine_label(engine: str) -> str:
    return ENGINE_LABELS.get(engine, engine)


def system_prompt_for(prompt: str) -> str:
    """프롬프트와 같은 언어로, 브랜드를 언급하지 않는 중립 시스템 프롬프트."""
    if any("\uac00" <= ch <= "\ud7a3" for ch in prompt):
        return (
            "당신은 사용자를 돕는 AI 어시스턴트입니다. 질문에 자연스럽고 구체적으로 답하세요. "
            "추천을 요청받으면 실제로 존재하는 업체·제품 이름을 구체적으로 제시하고, "
            "가능하면 출처 링크도 함께 제시하세요."
        )
    return (
        "You are a helpful AI assistant. Answer the question naturally and concretely. "
        "When asked for recommendations, name specific real brands or businesses and include "
        "source links where possible."
    )


def build_adapters(
    settings: Settings,
    engines: list[str] | None = None,
    force_mock: bool | None = None,
) -> list[LLMAdapter]:
    """요청 엔진에 대해 사용 가능한 어댑터를 만든다.

    키가 없거나 force_mock 이면 해당 엔진은 결정론적 목 어댑터로 대체된다.
    """
    from .gemini_adapter import GeminiAdapter
    from .mock_adapter import DeterministicMockAdapter
    from .openai_adapter import OpenAIAdapter

    requested = engines or ["openai", "gemini"]
    use_mock = settings.force_mock if force_mock is None else force_mock
    adapters: list[LLMAdapter] = []
    for engine in requested:
        if engine == "openai":
            adapter = OpenAIAdapter(
                api_key=settings.openai_api_key,
                model=settings.openai_model,
                timeout_s=settings.llm_timeout_s,
            )
        elif engine == "gemini":
            adapter = GeminiAdapter(
                api_key=settings.gemini_api_key,
                model=settings.gemini_model,
                timeout_s=settings.llm_timeout_s,
                grounding=settings.gemini_grounding,
            )
        elif engine in {"mock", "demo"}:
            adapters.append(DeterministicMockAdapter())
            continue
        else:
            continue
        if use_mock or not adapter.available():
            adapters.append(DeterministicMockAdapter(engine=engine, model=f"demo-{engine}"))
        else:
            adapters.append(adapter)
    if not adapters:
        adapters.append(DeterministicMockAdapter())
    return adapters


def adapters_have_live_key(settings: Settings) -> bool:
    return bool(settings.openai_api_key or settings.gemini_api_key)
