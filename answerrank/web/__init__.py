"""Jinja2 환경: 한/영 번역 헬퍼와 표시 필터."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, pass_context, select_autoescape

from ..i18n import normalize_lang, translate
from ..plans import get_plan
from ..utils import fmt_kst

PACKAGE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = PACKAGE_DIR / "templates"
STATIC_DIR = PACKAGE_DIR / "static"

env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


@pass_context
def _tr(ctx: Any, key: str, **fmt: Any) -> str:
    return translate(ctx.get("lang", "ko"), key, **fmt)


@pass_context
def _plan_name(ctx: Any, code: str) -> str:
    return get_plan(code).name(ctx.get("lang", "ko"))


def _krw(value: Any) -> str:
    try:
        return f"₩{int(value):,}"
    except (TypeError, ValueError):
        return "-"


def _usd(value: Any, decimals: int = 0) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "-"
    return f"${number:,.{decimals}f}"


def _pct(value: Any) -> str:
    try:
        return f"{float(value):.1f}%"
    except (TypeError, ValueError):
        return "-"


def _dt(value: Any, fmt: str = "%Y.%m.%d %H:%M") -> str:
    return fmt_kst(value, fmt)


def _initials(name: str | None) -> str:
    text = (name or "").strip()
    if not text:
        return "AR"
    parts = [p for p in text.split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return text[:2].upper()


env.filters["krw"] = _krw
env.filters["usd"] = _usd
env.filters["pct"] = _pct
env.filters["dt"] = _dt
env.filters["initials"] = _initials
env.filters["nl2br"] = lambda text: (str(text or "").replace("\n", "<br>"))
env.globals["tr"] = _tr
env.globals["plan_name"] = _plan_name
env.globals["get_plan"] = get_plan
env.globals["normalize_lang"] = normalize_lang


def render_template(name: str, **context: Any) -> str:
    context.setdefault("lang", "ko")
    return env.get_template(name).render(**context)
