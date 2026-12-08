"""Google Gemini 공식 generateContent API 어댑터.

Gemini 의 Google Search 그라운딩은 공식 API 기능이며, 응답 메타데이터로 인용 URL을
돌려준다(스크래핑 아님). GEMINI_GROUNDING=1 일 때만 켜서 원가를 통제한다.
"""
from __future__ import annotations

import time

import httpx

from .base import AdapterError, LLMResult

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiAdapter:
    engine = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash-lite",
        timeout_s: float = 45.0,
        max_output_tokens: int = 700,
        grounding: bool = False,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key or ""
        self.model = model
        self.timeout_s = timeout_s
        self.max_output_tokens = max_output_tokens
        self.grounding = grounding
        self._client = client

    @property
    def is_mock(self) -> bool:
        return False

    def available(self) -> bool:
        return bool(self.api_key)

    def _payload(self, prompt: str) -> dict:
        payload: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": self.max_output_tokens},
        }
        if self.grounding:
            payload["tools"] = [{"google_search": {}}]
        return payload

    def measure(self, prompt: str) -> LLMResult:
        if not self.available():
            raise AdapterError("Gemini API 키가 설정되지 않았습니다.")
        started = time.monotonic()
        url = f"{GEMINI_BASE}/{self.model}:generateContent"
        headers = {"x-goog-api-key": self.api_key, "Content-Type": "application/json"}
        try:
            if self._client is not None:
                response = self._client.post(url, json=self._payload(prompt), headers=headers, timeout=self.timeout_s)
            else:
                with httpx.Client(timeout=self.timeout_s) as client:
                    response = client.post(url, json=self._payload(prompt), headers=headers)
        except httpx.HTTPError as exc:
            raise AdapterError(f"Gemini 호출 실패: {type(exc).__name__}") from None

        if response.status_code >= 400:
            raise AdapterError(f"Gemini API 오류 {response.status_code}: {_safe_error(response)}")
        try:
            data = response.json()
            candidate = (data.get("candidates") or [])[0]
            parts = candidate.get("content", {}).get("parts", [])
            text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            usage = data.get("usageMetadata") or {}
        except (IndexError, KeyError, ValueError):
            raise AdapterError("Gemini 응답 형식을 해석할 수 없습니다.") from None

        citations_meta: list[dict] = []
        grounding = candidate.get("groundingMetadata") or {}
        for chunk in grounding.get("groundingChunks") or []:
            web = (chunk or {}).get("web") or {}
            if web.get("uri"):
                citations_meta.append({"url": web["uri"], "title": web.get("title") or ""})

        latency = int((time.monotonic() - started) * 1000)
        return LLMResult(
            text=text,
            engine=self.engine,
            model=self.model,
            tokens_in=int(usage.get("promptTokenCount") or 0),
            tokens_out=int(usage.get("candidatesTokenCount") or 0),
            latency_ms=latency,
            meta={"citations": citations_meta, "finish_reason": candidate.get("finishReason")},
        )


def _safe_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
        err = payload.get("error") or {}
        msg = err.get("message") if isinstance(err, dict) else None
        return (msg or "")[:200]
    except ValueError:
        return response.text[:200]
