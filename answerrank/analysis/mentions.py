"""브랜드/경쟁사 언급·순위 추출.

- 언급 여부: 브랜드명 또는 별칭이 답변에 등장하는가
- 순위: 브랜드와 경쟁사가 처음 등장한 위치를 비교해 1부터 매긴 순위
- 경쟁사: 이름별 언급 횟수와 순위
"""
from __future__ import annotations

import re
from typing import Any

from ..llm.base import BrandContext

_HANGUL_RE = re.compile(r"[\uac00-\ud7a3]")


def _names_for(entity: dict[str, Any] | str) -> list[str]:
    if isinstance(entity, str):
        return [entity.strip()] if entity.strip() else []
    names = [str(entity.get("name", "")).strip()]
    for alias in entity.get("aliases") or []:
        alias = str(alias).strip()
        if alias:
            names.append(alias)
    return [n for n in names if n]


def _find_pattern(name: str) -> re.Pattern[str]:
    if _HANGUL_RE.search(name):
        # 한국어는 조사가 붙으므로 부분 일치 (예: '연세치과' in '연세치과에서')
        return re.compile(re.escape(name), re.IGNORECASE)
    # 라틴 문자는 단어 경계 (예: 'Apple' 이 'Pineapple' 에 걸리지 않도록)
    return re.compile(r"(?<![0-9A-Za-z])" + re.escape(name) + r"(?![0-9A-Za-z])", re.IGNORECASE)


def find_entity(text: str, names: list[str]) -> tuple[int, int | None]:
    """(언급 횟수, 첫 등장 위치). 여러 별칭 중 가장 긴 이름 기준으로 중복 집계를 피한다."""
    if not text:
        return 0, None
    counts: list[int] = []
    firsts: list[int] = []
    for name in sorted(set(names), key=len, reverse=True):
        pattern = _find_pattern(name)
        matches = list(pattern.finditer(text))
        if matches:
            counts.append(len(matches))
            firsts.append(matches[0].start())
    if not firsts:
        return 0, None
    return max(counts), min(firsts)


def analyze_mentions(text: str, ctx: BrandContext) -> dict[str, Any]:
    brand_names = ctx.all_brand_names()
    brand_count, brand_first = find_entity(text, brand_names)

    entities: list[dict[str, Any]] = []
    if brand_first is not None:
        entities.append({"name": ctx.brand, "count": brand_count, "first": brand_first, "is_brand": True})

    for comp_name in ctx.competitor_names():
        comp = next(
            (
                c
                for c in ctx.competitors or []
                if (c if isinstance(c, str) else c.get("name")) == comp_name
            ),
            comp_name,
        )
        count, first = find_entity(text, _names_for(comp))
        if first is not None:
            entities.append({"name": comp_name, "count": count, "first": first, "is_brand": False})

    entities.sort(key=lambda e: e["first"])
    for rank, entity in enumerate(entities, start=1):
        entity["rank"] = rank

    brand_entity = next((e for e in entities if e["is_brand"]), None)
    competitors = [
        {"name": e["name"], "count": e["count"], "rank": e["rank"]}
        for e in entities
        if not e["is_brand"]
    ]
    return {
        "brand_mentioned": brand_entity is not None,
        "brand_mentions": brand_count,
        "brand_rank": brand_entity["rank"] if brand_entity else None,
        "competitors": competitors,
        "entity_order": [e["name"] for e in entities],
    }


def brand_context_window(text: str, names: list[str], window: int = 160) -> str:
    """감성 분석용 브랜드 주변 문맥."""
    _, first = find_entity(text, names)
    if first is None:
        return ""
    return text[max(0, first - window // 2) : first + window]
