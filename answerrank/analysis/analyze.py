"""측정 결과 분석 오케스트레이션과 지표 집계."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable, Sequence

from ..llm.base import BrandContext, LLMResult
from ..utils import fmt_kst, sha256_hex, to_kst, utcnow
from .citations import extract_citations
from .mentions import analyze_mentions
from .sentiment import analyze_sentiment


@dataclass
class MeasurementResult:
    prompt: str
    engine: str
    model: str
    answer_text: str
    response_hash: str
    brand_mentioned: bool
    brand_rank: int | None
    brand_mentions: int
    sentiment: str
    sentiment_score: float
    competitors: list[dict[str, Any]]
    citations: list[dict[str, Any]]
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int
    measured_at: datetime
    is_mock: bool = False
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt,
            "engine": self.engine,
            "model": self.model,
            "answer_text": self.answer_text,
            "response_hash": self.response_hash,
            "brand_mentioned": self.brand_mentioned,
            "brand_rank": self.brand_rank,
            "brand_mentions": self.brand_mentions,
            "sentiment": self.sentiment,
            "sentiment_score": self.sentiment_score,
            "competitors": self.competitors,
            "citations": self.citations,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "cost_usd": self.cost_usd,
            "latency_ms": self.latency_ms,
            "measured_at": self.measured_at.isoformat(),
            "is_mock": self.is_mock,
        }


def analyze_response(
    ctx: BrandContext,
    prompt: str,
    result: LLMResult,
    cost_usd: float,
    measured_at: datetime | None = None,
) -> MeasurementResult:
    measured = measured_at or utcnow()
    mentions = analyze_mentions(result.text, ctx)
    sentiment, score = analyze_sentiment(result.text, ctx.all_brand_names())
    citations = extract_citations(
        result.text,
        meta=result.meta,
        brand_domain=ctx.domain,
        competitor_domains=ctx.competitor_domains(),
    )
    stamp = measured.strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = sha256_hex(f"{result.engine}|{result.model}|{prompt}|{result.text}|{stamp}")
    return MeasurementResult(
        prompt=prompt,
        engine=result.engine,
        model=result.model,
        answer_text=result.text,
        response_hash=digest,
        brand_mentioned=mentions["brand_mentioned"],
        brand_rank=mentions["brand_rank"],
        brand_mentions=mentions["brand_mentions"],
        sentiment=sentiment,
        sentiment_score=score,
        competitors=mentions["competitors"],
        citations=citations,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        cost_usd=round(cost_usd, 6),
        latency_ms=result.latency_ms,
        measured_at=measured,
        is_mock=bool(result.meta.get("mock")),
    )


def _v(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def compute_metrics(measurements: Sequence[Any]) -> dict[str, Any]:
    """Measurement ORM / dict 혼용 가능한 지표 집계."""
    items = list(measurements)
    answer_count = len(items)
    if answer_count == 0:
        return {
            "answer_count": 0,
            "engine_count": 0,
            "prompt_count": 0,
            "mention_count": 0,
            "mention_rate": 0.0,
            "avg_rank": None,
            "sov": 0.0,
            "citation_rate": 0.0,
            "sentiment": {"positive": 0, "neutral": 0, "negative": 0, "absent": 0},
            "engines": [],
            "competitors": [],
            "cited_domains": [],
            "brand_mentions_total": 0,
        }

    mention_count = sum(1 for m in items if _v(m, "brand_mentioned"))
    ranks = [int(_v(m, "brand_rank")) for m in items if _v(m, "brand_rank")]
    brand_mentions_total = sum(int(_v(m, "brand_mentions") or 0) for m in items)

    sentiment_counts = {"positive": 0, "neutral": 0, "negative": 0, "absent": 0}
    for m in items:
        label = str(_v(m, "sentiment") or "absent")
        if label not in sentiment_counts:
            label = "neutral"
        sentiment_counts[label] += 1

    comp_mentions: dict[str, int] = {}
    comp_answers: dict[str, int] = {}
    for m in items:
        for comp in _v(m, "competitors") or []:
            name = str(comp.get("name") or "").strip()
            if not name:
                continue
            comp_mentions[name] = comp_mentions.get(name, 0) + int(comp.get("count") or 0)
            comp_answers[name] = comp_answers.get(name, 0) + 1

    competitor_total = sum(comp_mentions.values())
    denominator = brand_mentions_total + competitor_total
    sov = round(brand_mentions_total / denominator * 100, 1) if denominator else 0.0

    comp_sov = [
        {
            "name": name,
            "mentions": comp_mentions[name],
            "answers": comp_answers.get(name, 0),
            "sov": round(comp_mentions[name] / denominator * 100, 1) if denominator else 0.0,
        }
        for name in sorted(comp_mentions, key=lambda n: (-comp_mentions[n], n))
    ]

    domain_counts: dict[tuple[str, str], int] = {}
    for m in items:
        for cite in _v(m, "citations") or []:
            dom = str(cite.get("domain") or "").strip()
            if not dom:
                continue
            key = (dom, str(cite.get("kind") or "other"))
            domain_counts[key] = domain_counts.get(key, 0) + 1
    cited_domains = [
        {"domain": dom, "kind": kind, "count": count}
        for (dom, kind), count in sorted(domain_counts.items(), key=lambda kv: (-kv[1], kv[0][0]))
    ]

    engines: dict[str, list[Any]] = {}
    for m in items:
        engines.setdefault(str(_v(m, "engine") or "unknown"), []).append(m)

    engine_stats = []
    for engine, rows in sorted(engines.items()):
        e_mentions = sum(1 for r in rows if _v(r, "brand_mentioned"))
        e_ranks = [int(_v(r, "brand_rank")) for r in rows if _v(r, "brand_rank")]
        e_brand_mentions = sum(int(_v(r, "brand_mentions") or 0) for r in rows)
        e_comp_total = sum(
            int(c.get("count") or 0) for r in rows for c in (_v(r, "competitors") or [])
        )
        e_denom = e_brand_mentions + e_comp_total
        engine_stats.append(
            {
                "engine": engine,
                "answers": len(rows),
                "mention_count": e_mentions,
                "mention_rate": round(e_mentions / len(rows) * 100, 1),
                "avg_rank": round(sum(e_ranks) / len(e_ranks), 1) if e_ranks else None,
                "sov": round(e_brand_mentions / e_denom * 100, 1) if e_denom else 0.0,
                "cost_usd": round(sum(float(_v(r, "cost_usd") or 0) for r in rows), 6),
            }
        )

    with_citations = sum(1 for m in items if _v(m, "citations"))
    prompts = {str(_v(m, "prompt") or "") for m in items}

    return {
        "answer_count": answer_count,
        "engine_count": len(engines),
        "prompt_count": len(prompts),
        "mention_count": mention_count,
        "mention_rate": round(mention_count / answer_count * 100, 1),
        "avg_rank": round(sum(ranks) / len(ranks), 1) if ranks else None,
        "sov": sov,
        "citation_rate": round(with_citations / answer_count * 100, 1),
        "sentiment": sentiment_counts,
        "engines": engine_stats,
        "competitors": comp_sov,
        "cited_domains": cited_domains[:12],
        "brand_mentions_total": brand_mentions_total,
    }


def trend_series(measurements: Iterable[Any], max_points: int = 30) -> list[dict[str, Any]]:
    """KST 날짜(일간) 기준 언급률 추이. 그래프용."""
    buckets: dict[str, list[Any]] = {}
    for m in measurements:
        measured = _v(m, "measured_at")
        if not isinstance(measured, datetime):
            continue
        k = to_kst(measured)
        if k is None:
            continue
        buckets.setdefault(k.strftime("%Y-%m-%d"), []).append(m)
    series = []
    for day in sorted(buckets)[-max_points:]:
        rows = buckets[day]
        mentions = sum(1 for r in rows if _v(r, "brand_mentioned"))
        brand_mentions = sum(int(_v(r, "brand_mentions") or 0) for r in rows)
        comp_mentions = sum(
            int(c.get("count") or 0) for r in rows for c in (_v(r, "competitors") or [])
        )
        denom = brand_mentions + comp_mentions
        series.append(
            {
                "date": day,
                "label": day[5:].replace("-", "."),
                "answers": len(rows),
                "mention_rate": round(mentions / len(rows) * 100, 1),
                "sov": round(brand_mentions / denom * 100, 1) if denom else 0.0,
            }
        )
    return series


def evidence_line(measured_at: datetime | None) -> str:
    return fmt_kst(measured_at, "%Y.%m.%d %H:%M KST")
