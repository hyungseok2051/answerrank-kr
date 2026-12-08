# 검증 결과 (2026-12-08 기준)

실행 환경: Python 3.12.16 · FastAPI 0.165.2 · SQLAlchemy 2.1.10 · httpx 0.29.0 · pytest 9.2.0 · Jinja2 3.1.6

## 1. 자동 테스트

```bash
cd work/answerrank-kr
python3 -m pytest
```

```
54 passed, 2 skipped in 7.57s
```

| 파일 | 개수 | 내용 |
|---|---|---|
| `tests/test_isolation.py` | 4 | 대행사 간 클라이언트·측정·리포트·API 격리 |
| `tests/test_credits.py` | 9 | 플랜 마진 80% 강제, 대행사 전체 호출/원가 상한 차단, 원가 누적, 쿼터 |
| `tests/test_analysis.py` | 8 | 인용 파서·분류, 언급 순위, 한글/영문 경계, 감성, SoV 추이, 해시 |
| `tests/test_reports.py` | 6 | 한/영 화이트라벨 리포트, 브랜딩 스냅샷, 공유 링크, 키 미노출 |
| `tests/test_scheduler.py` | 5 | KST 주간/일간 다음 실행 계산, due 필터, 틱 재예약 |
| `tests/test_web.py` | 16 | 랜딩·요금제·한영 전환·CSRF·인증·무료진단 제한·체크아웃·크론·웹훅 |
| `tests/test_secrets.py` | 6 | 저장소 내 키 패턴 0건, .env.example 플레이스홀더, i18n 키 패리티 |
| `tests/test_live_smoke.py` | 2 | (기본 skip) 실제 OpenAI/Gemini 스모크 |

`2 skipped` 는 실 API 스모크 테스트이며, 아래에서 별도 실행했습니다.

## 2. 실 API 스모크 (선택)

```bash
RUN_LIVE_TESTS=1 python3 -m pytest tests/test_live_smoke.py -m live -v
```

```
tests/test_live_smoke.py ..      [100%]
2 passed in 19.74s
```

- OpenAI: `gpt-5-mini-2025-08-07` 응답 수신 (실패 없음)
- Gemini: `gemini-3.5-flash-lite` 응답 수신 (실패 없음)

### 여기서 발견해 수정한 실제 호환성 문제 2건

1. **Gemini `gemini-2.5-flash-lite` 는 신규 사용자에게 404** (“no longer available to new users”).
   → 기본 모델을 `gemini-3.5-flash-lite` 로 변경 (config·.env.example·문서).
2. **OpenAI GPT-5 계열은 추론(reasoning) 토큰이 출력 예산을 먼저 소모**해 빈 문자열이 반환됨
   (`finish_reason=length`, 120 tokens).
   → `reasoning_effort="low"` + `max_completion_tokens` 기본 1,500 으로 조정.

## 3. 실 엔드투엔드 측정 1회

단일 프롬프트(“성수동 스페셜티 커피 맛집 한 곳만 추천해줘”)를 두 엔진으로 실제 측정:

```
status: ok, answers: 2, cost_usd: 0.001545
openai  gpt-5-mini-2025-08-07      86 in / 459 out   7.3s  citations 2  $0.000961
gemini  gemini-3.5-flash-lite      17 in / 288 out   6.7s  citations 0  $0.000584
```

- 브랜드(가상)는 두 답변 모두 미언급 → `brand_mentioned=false` 로 정확히 판정
- Gemini 답변의 경쟁사 “센터커피” 실제 언급을 경쟁사 목록에 잡아냄
- OpenAI 답변의 실제 URL 2건(anthracitecoffee.com, instagram.com)을 인용으로 추출
- 원문·해시·모델명·지연·토큰이 모두 저장됨 → `logs/live_check_result.json`

총 실 API 지출: 약 **$0.005 (₩7 내외)** — 스모크 2회 + 엔드투엔드 1회.

## 4. 서버 기동 스모크

```bash
DATABASE_URL=sqlite:///./run_check.db SECRET_KEY=run-check FORCE_MOCK=1 \
  python3 -m uvicorn answerrank.main:app --host 127.0.0.1 --port 8123
```

```
GET /healthz  → 200 {"ok":true,"app":"AnswerRank KR","mock_mode":true,...}
GET /         → 200
GET /pricing  → 200
```

## 5. 검증하지 못한 것

- **Docker 이미지 빌드**: 이 실행 환경에 Docker 가 없어 `docker build` 를 실제로 돌리지 못했습니다.
  Dockerfile 은 표준 `python:3.12-slim` + uvicorn 구성이며, 헬스체크는 Python 표준 라이브러리만 사용합니다.
- **외부 배포**: 브리프 지시대로 배포하지 않았습니다. 절차는 `DEPLOY_ANSWERRANK_KO.md`.
- **브라우저 렌더링 픽셀 검증**: 브라우저 도구를 쓰지 않는 조건이라 HTML 구조·문자열·응답 코드로 검증했습니다.
  대신 실제 생성된 리포트를 `samples/report_sample_ko.html`, `samples/report_sample_en.html` 로 저장했습니다.
- **Polar 실 결제**: 실제 상품/키가 없어 서명 검증·리다이렉트를 테스트 코드로만 검증했습니다.
