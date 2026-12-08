"""ASGI 엔트리포인트: `uvicorn answerrank.main:app`."""
from __future__ import annotations

from .web.app import create_app

app = create_app()

__all__ = ["app", "create_app"]
