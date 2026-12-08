"""인라인 SVG 차트 (외부 JS/CDN 없이 콘솔·리포트에서 공용)."""
from __future__ import annotations

from markupsafe import Markup


def _esc(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def line_chart(
    points: list[dict],
    width: int = 720,
    height: int = 200,
    color: str = "#4F46E5",
    empty_label: str = "데이터 없음",
) -> Markup:
    """points: [{label, value}] value=0~100."""
    pad_l, pad_r, pad_t, pad_b = 34, 12, 14, 26
    inner_w = width - pad_l - pad_r
    inner_h = height - pad_t - pad_b
    if not points:
        return Markup(
            f'<div class="chart-empty" style="height:{height}px">{_esc(empty_label)}</div>'
        )
    n = len(points)
    step = inner_w / max(n - 1, 1)
    coords = []
    for i, p in enumerate(points):
        try:
            value = max(0.0, min(100.0, float(p.get("value") or 0)))
        except (TypeError, ValueError):
            value = 0.0
        x = pad_l + step * i
        y = pad_t + inner_h - (value / 100) * inner_h
        coords.append((x, y, value, str(p.get("label") or "")))

    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y, _, _) in enumerate(coords))
    area = (
        f"M{coords[0][0]:.1f},{pad_t + inner_h:.1f} "
        + " ".join(f"L{x:.1f},{y:.1f}" for x, y, _, _ in coords)
        + f" L{coords[-1][0]:.1f},{pad_t + inner_h:.1f} Z"
    )
    grid = []
    for pct in (0, 25, 50, 75, 100):
        gy = pad_t + inner_h - (pct / 100) * inner_h
        grid.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" class="grid"/>'
            f'<text x="{pad_l - 6}" y="{gy + 3:.1f}" class="axis" text-anchor="end">{pct}</text>'
        )
    dots = []
    if n == 1:
        x, y, value, label = coords[0]
        dots.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" '
            f'stroke="{color}" stroke-width="2" stroke-dasharray="4 4" opacity=".5"/>'
        )
    for i, (x, y, value, label) in enumerate(coords):
        dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="{color}"><title>{_esc(label)}: {value:.0f}%</title></circle>')
        if n <= 8 or i in (0, n - 1) or i % max(1, n // 6) == 0:
            dots.append(
                f'<text x="{x:.1f}" y="{height - 8}" class="axis" text-anchor="middle">{_esc(label)}</text>'
            )
    return Markup(
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" aria-label="trend chart" '
        f'preserveAspectRatio="none">'
        f'{"".join(grid)}'
        f'<path d="{area}" fill="{color}" opacity="0.10"/>'
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linecap="round"/>'
        f'{"".join(dots)}'
        f"</svg>"
    )


def bar_chart(
    items: list[dict],
    color: str = "#4F46E5",
    max_value: float | None = None,
    empty_label: str = "데이터 없음",
) -> Markup:
    """items: [{label, value, note?}] 가로 막대."""
    if not items:
        return Markup(f'<div class="chart-empty">{_esc(empty_label)}</div>')
    top = max_value or max([float(i.get("value") or 0) for i in items] + [1.0])
    rows = []
    for item in items:
        try:
            value = float(item.get("value") or 0)
        except (TypeError, ValueError):
            value = 0.0
        pct = max(0.0, min(100.0, value / top * 100))
        label = _esc(str(item.get("label") or ""))
        note = _esc(str(item.get("note") or f"{value:.1f}%"))
        fill = item.get("color") or color
        rows.append(
            f'<div class="bar-row"><div class="bar-label">{label}</div>'
            f'<div class="bar-track"><div class="bar-fill" style="width:{pct:.1f}%;background:{fill}"></div></div>'
            f'<div class="bar-value">{note}</div></div>'
        )
    return Markup(f'<div class="bar-chart">{"".join(rows)}</div>')


def sentiment_bar(sentiment: dict[str, int]) -> Markup:
    total = sum(int(v or 0) for v in sentiment.values()) or 1
    parts = []
    palette = {"positive": "#10B981", "neutral": "#94A3B8", "negative": "#EF4444", "absent": "#E2E8F0"}
    for key in ("positive", "neutral", "negative", "absent"):
        value = int(sentiment.get(key) or 0)
        if value <= 0:
            continue
        pct = value / total * 100
        parts.append(
            f'<div class="sb-seg" style="width:{pct:.1f}%;background:{palette[key]}" '
            f'title="{key}: {value}"></div>'
        )
    if not parts:
        parts.append('<div class="sb-seg" style="width:100%;background:#E2E8F0"></div>')
    return Markup(f'<div class="sentiment-bar">{"".join(parts)}</div>')
