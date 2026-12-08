"""OpenAI 공식 Chat Completions API 어댑터 (httpx, SDK 불필요)."""
from __future__ import annotations

import time

import httpx

from .base import AdapterError, LLMResult, system_prompt_for

OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"


class OpenAIAdapter:
    engine = "openai"

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-5-mini",
        timeout_s: float = 45.0,
        max_output_tokens: int = 1500,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key or ""
        self.model = model
        self.timeout_s = timeout_s
        self.max_output_tokens = max_output_tokens
        self._client = client

    @property
    def is_mock(self) -> bool:
        return False

    def available(self) -> bool:
        return bool(self.api_key)

    def _payload(self, prompt: str) -> dict:
        payload: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt_for(prompt)},
                {"role": "user", "content": prompt},
            ],
        }
        # gpt-5 / o 시리즈는 max_completion_tokens 를 쓴다.
        if self.model.startswith(("gpt-5", "o1", "o3", "o4")):
            payload["max_completion_tokens"] = self.max_output_tokens
            # 추론 모델은 reasoning 토큰이 출력 예산을 먼저 소비한다.
            # 낮은 추론 강도로 고정해 측정 원가와 지연을 통제한다.
            payload["reasoning_effort"] = "low"
        else:
            payload["max_tokens"] = self.max_output_tokens
        return payload

    def measure(self, prompt: str) -> LLMResult:
        if not self.available():
            raise AdapterError("OpenAI API 키가 설정되지 않았습니다.")
        started = time.monotonic()
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            if self._client is not None:
                response = self._client.post(
                    OPENAI_CHAT_URL, json=self._payload(prompt), headers=headers, timeout=self.timeout_s
                )
            else:
                with httpx.Client(timeout=self.timeout_s) as client:
                    response = client.post(OPENAI_CHAT_URL, json=self._payload(prompt), headers=headers)
        except httpx.HTTPError as exc:  # 네트워크 오류 — 키는 메시지에 담지 않는다
            raise AdapterError(f"OpenAI 호출 실패: {type(exc).__name__}") from None

        if response.status_code >= 400:
            raise AdapterError(f"OpenAI API 오류 {response.status_code}: {_safe_error(response)}")
        try:
            data = response.json()
            text = data["choices"][0]["message"]["content"] or ""
            usage = data.get("usage") or {}
        except (KeyError, IndexError, ValueError):
            raise AdapterError("OpenAI 응답 형식을 해석할 수 없습니다.") from None

        citations_meta: list[dict] = []
        message = data["choices"][0].get("message", {})
        for annotation in message.get("annotations") or []:
            if isinstance(annotation, dict) and annotation.get("type") == "url_citation":
                cite = annotation.get("url_citation") or {}
                if cite.get("url"):
                    citations_meta.append({"url": cite["url"], "title": cite.get("title") or ""})

        latency = int((time.monotonic() - started) * 1000)
        return LLMResult(
            text=text.strip(),
            engine=self.engine,
            model=data.get("model") or self.model,
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            latency_ms=latency,
            meta={"citations": citations_meta, "finish_reason": data["choices"][0].get("finish_reason")},
        )


def _safe_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
        err = payload.get("error") or {}
        msg = err.get("message") if isinstance(err, dict) else None
        return (msg or "")[:200]
    except ValueError:
        return response.text[:200]
