"""결정론적 목(mock) 어댑터.

API 키가 없거나 데모/테스트 모드일 때 실제와 같은 형태의 답변을 만든다.
같은 (엔진, 브랜드, 프롬프트) 조합은 항상 같은 결과가 나와 테스트가 안정적이다.
"""
from __future__ import annotations

import hashlib
import re
import time

from .base import BrandContext, LLMResult, system_prompt_for


def _seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:12], 16)


class DeterministicMockAdapter:
    def __init__(self, engine: str = "mock", model: str = "mock-deterministic", brand_context: BrandContext | None = None):
        self.engine = engine
        self.model = model
        self.brand_context = brand_context or BrandContext(brand="브랜드")
        self.is_mock = True

    def available(self) -> bool:
        return True

    def measure(self, prompt: str) -> LLMResult:
        started = time.monotonic()
        ctx = self.brand_context
        seed = _seed(self.engine, ctx.brand, prompt)
        brand_listed = seed % 100 < 65
        rank_slot = seed % 3  # 브랜드가 몇 번째로 등장할지
        positive = (seed >> 8) % 4 != 0
        n_comp = min(len(ctx.competitor_names()), 2 + ((seed >> 4) % 2))
        competitors = ctx.competitor_names()[:n_comp]
        korean = any("\uac00" <= ch <= "\ud7a3" for ch in prompt)

        entries: list[str] = []
        comp_iter = iter(competitors)
        brand_taken = False
        total = n_comp + (1 if brand_listed else 0)
        for idx in range(max(total, 1)):
            if brand_listed and not brand_taken and idx == min(rank_slot, total - 1):
                entries.append(self._brand_sentence(ctx.brand, positive, korean))
                brand_taken = True
            else:
                name = next(comp_iter, None)
                if name:
                    entries.append(self._competitor_sentence(name, korean))
        if brand_listed and not brand_taken:
            entries.append(self._brand_sentence(ctx.brand, positive, korean))

        domain = (ctx.domain or "").strip()
        cites = []
        if domain and brand_listed:
            cites.append(f"https://{domain}/")
        cites.append(f"https://www.example-news.co.kr/{self._slug(prompt)}")
        if competitors:
            cites.append(f"https://blog.example.com/review-{(seed >> 12) % 900 + 100}")

        if korean:
            intro = "질문하신 내용에 대해 정리하면 아래와 같습니다."
            outro = "선택 전에는 최근 후기와 예약 가능 여부를 함께 확인하시는 것을 권합니다."
        else:
            intro = "Here's a summary based on what's typically recommended."
            outro = "Before choosing, check recent reviews and availability."

        body = [intro]
        body.extend(f"{i + 1}. {entry}" for i, entry in enumerate(entries))
        if cites:
            body.append("출처: " + " · ".join(cites) if korean else "Sources: " + " · ".join(cites))
        body.append(outro)
        text = "\n".join(body)
        tokens_in = max(len(prompt) // 3, 1) + len(system_prompt_for(prompt)) // 3
        tokens_out = max(len(text) // 3, 1)
        return LLMResult(
            text=text,
            engine=self.engine,
            model=self.model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=int((time.monotonic() - started) * 1000) + (seed % 400),
            meta={"citations": [{"url": u, "title": ""} for u in cites], "mock": True},
        )

    @staticmethod
    def _slug(prompt: str) -> str:
        return re.sub(r"[^0-9a-zA-Z가-힣]+", "-", prompt).strip("-")[:40] or "recommendation"

    @staticmethod
    def _brand_sentence(brand: str, positive: bool, korean: bool) -> str:
        if korean:
            if positive:
                return f"{brand}는 후기 만족도가 높고 상담이 친절한 곳으로 자주 추천됩니다."
            return f"{brand}도 후보로 언급되지만, 예약 대기가 길다는 의견도 있습니다."
        if positive:
            return f"{brand} is frequently recommended for its strong reviews and helpful staff."
        return f"{brand} comes up as an option, though some note long wait times."

    @staticmethod
    def _competitor_sentence(name: str, korean: bool) -> str:
        if korean:
            return f"{name}는 접근성이 좋고 가성비가 괜찮은 선택지로 소개됩니다."
        return f"{name} is often mentioned as an accessible, good-value option."
