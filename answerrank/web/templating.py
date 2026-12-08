"""Jinja 환경/렌더링 (web/__init__.py 에서 재노출)."""
from . import STATIC_DIR, TEMPLATES_DIR, env, render_template

__all__ = ["env", "render_template", "TEMPLATES_DIR", "STATIC_DIR"]
