"""AI 답변에서 인용 URL을 추출·분류한다.

LLM 답변에는 ① 마크다운 링크 ② 본문 URL ③ API 메타데이터(그라운딩/애노테이션) 형태로
출처가 들어온다. 세 가지를 모두 모아 중복 제거하고 도메인 단위로 분류한다.
"""
from __future__ import annotations

import re
from typing import Any, Iterable
from urllib.parse import urlsplit

MARKDOWN_LINK_RE = re.compile(r"\[([^\]]{0,200})\]\((https?://[^)\s]+)\)")
URL_RE = re.compile(r"https?://[^\s<>\"'\]\[\)\(]+")
TRAILING = ".,;:!?)\"'»”’】]"

CITATION_SOURCES = ("markdown", "metadata", "inline")


def _clean_url(raw: str) -> str:
    url = (raw or "").strip()
    while url and url[-1] in TRAILING:
        url = url[:-1]
    return url


def domain_of(url: str) -> str:
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    host = host.lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def _normalize_domain(value: str | None) -> str:
    if not value:
        return ""
    value = value.strip().lower()
    if "://" in value:
        value = domain_of(value)
    value = value.split("/")[0]
    if value.startswith("www."):
        value = value[4:]
    return value


def classify_citation(domain: str, brand_domain: str | None, competitor_domains: Iterable[str] | None = None) -> str:
    """owned(브랜드 자사) / competitor / earned(제3자 매체) / other."""
    dom = _normalize_domain(domain)
    if not dom:
        return "other"
    brand = _normalize_domain(brand_domain)
    if brand and (dom == brand or dom.endswith("." + brand)):
        return "owned"
    for comp in competitor_domains or []:
        c = _normalize_domain(comp)
        if c and (dom == c or dom.endswith("." + c)):
            return "competitor"
    if any(x in dom for x in ("blog.", "news.", "cafe.", "tistory", "brunch", "medium", "reddit", "namu.wiki")):
        return "earned"
    return "other"


def extract_citations(
    text: str,
    meta: dict[str, Any] | None = None,
    brand_domain: str | None = None,
    competitor_domains: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """답변 텍스트 + API 메타데이터에서 인용 URL 목록을 순서 보존·중복 제거해 반환."""
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(url: str, source: str, title: str = "") -> None:
        url = _clean_url(url)
        if not url or not url.lower().startswith(("http://", "https://")):
            return
        key = url.split("#", 1)[0].rstrip("/")
        if key in seen:
            if title:
                for item in found:
                    if item["url"].split("#", 1)[0].rstrip("/") == key and not item.get("title"):
                        item["title"] = title
            return
        seen.add(key)
        dom = domain_of(url)
        found.append(
            {
                "url": url,
                "domain": dom,
                "title": title or "",
                "source": source,
                "kind": classify_citation(dom, brand_domain, competitor_domains),
            }
        )

    for match in MARKDOWN_LINK_RE.finditer(text or ""):
        add(match.group(2), "markdown", match.group(1).strip())

    for cite in (meta or {}).get("citations", []) or []:
        if isinstance(cite, dict) and cite.get("url"):
            add(str(cite["url"]), "metadata", str(cite.get("title") or ""))

    for match in URL_RE.finditer(text or ""):
        add(match.group(0), "inline")

    return found
