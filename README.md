# AnswerRank KR — 국내·글로벌 GEO 대행사 화이트라벨 콘솔

ChatGPT·Gemini 공식 API에 실제 구매 질문을 던져 **브랜드 언급·순위·감성·인용 URL**을 매주/매일 측정하고,
대행사 로고가 들어간 **화이트라벨 리포트**로 내보내는 멀티테넌트 SaaS입니다.

- **법적 위험 0%**: 공식 LLM API만 사용. SERP 스크래핑·비공식 계정·자동 게시 없음.
- **사업자등록 없이 판매 가능**: Polar.sh USD 구독($59/$199/$399)이 1차 결제 경로(Merchant of Record).
  KRW 금액은 참고 표기이며, 국내 PG/세금계산서는 나중에 옵션으로 붙입니다.
- **한/영 이중 언어**: 콘솔·무료 진단·화이트라벨 리포트 모두 `KO / EN` 전환.

---

## 1. 5분 실행

```bash
cd work/answerrank-kr
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # 값은 비워도 됨(없으면 데모 모드)
uvicorn answerrank.main:app --reload
```

- http://localhost:8000 — 랜딩
- http://localhost:8000/free-check — 무료 3-프롬프트 진단
- http://localhost:8000/signup — 대행사 계정 생성 → `/dashboard`
- http://localhost:8000/api/docs — REST API 문서

데모 데이터(대행사 1 + 클라이언트 3 + 측정 + 리포트):

```bash
python scripts/seed_demo.py
# 로그인: demo@answerrank.kr / demo1234!
```

> API 키가 없으면 자동으로 결정론적 **데모(목) 엔진**으로 동작합니다. 과금 0원.

---

## 2. 핵심 기능

| 영역 | 구현 |
|---|---|
| 멀티테넌시 | `Agency → Client → PromptSet → Schedule → Run → Measurement`, 모든 콘솔·API 쿼리가 `agency_id`로 스코프 |
| 측정 어댑터 | OpenAI Chat Completions / Gemini generateContent (httpx, SDK 불필요). Gemini 공식 Search 그라운딩 옵션 |
| 분석 | 브랜드 언급 여부·경쟁사 대비 순위·감성(한/영 규칙 기반)·인용 URL(마크다운/본문/메타데이터) |
| 증적 | 답변 원문 + 모델명 + 시각 + SHA-256 해시 저장, 리포트에 그대로 게재 |
| 크레딧 하네스 | 클라이언트별 월 호출·원가 집계, 플랜 상한에서 **API 호출 전 차단**, 마진 80% 이상 고정 |
| 화이트라벨 리포트 | 대행사 로고·상호·컬러·연락처, SoV 추이/경쟁사 비교/프롬프트별 증적, A4 인쇄(PDF 저장), 공유 링크 |
| 무료 진단 | `/free-check` 3개 질문, IP당 일 3회 제한, 결과 공유 링크 + 가격 CTA |
| 스케줄러 | 주간/일간, `python -m answerrank.scheduler tick` 또는 `POST /api/internal/cron/tick` |
| 결제 | Polar USD 체크아웃 링크 + 웹훅 서명 검증(플랜 자동 반영), 국내 PG 훅은 설정만 |
| REST API | Pro 플랜, `Authorization: Bearer <agency.api_key>` |

---

## 3. 요금제와 원가 정책

| 플랜 | 가격(결제) | 참고 KRW | 클라이언트 | 프롬프트 | 주기 | 월 호출 상한 | 월 원가 상한 | 마진 |
|---|---|---|---|---|---|---|---|---|
| Starter | **$59/mo** | ₩79,000 | 1 | 20 | 주 1회 | 120 | $10 | 83.1% |
| Agency | **$199/mo** | ₩299,000 | 10 | 100 | 주 2회 | 1,500 | $38 | 80.9% |
| Agency Pro | **$399/mo** | ₩590,000 | 30 | 300 | 매일 | 6,000 | $75 | 81.2% |

- 마진은 `plans.py` 의 `margin_at_cap()` 로 계산되며 **테스트가 80% 이상을 강제**합니다.
- 원가 상한을 다 써도 마진이 깨지지 않고, 상한에 닿으면 다음 호출부터 자동 차단됩니다.
- 대행사는 클라이언트 1곳만 붙어도 본전 이상(Agency 기준 클라이언트 1곳 원가 ≈ $0.5~$4).

---

## 4. 구조

```
answerrank/
  config.py          환경변수/.env
  plans.py           요금제·원가 상한·마진 계산
  models.py          SQLAlchemy 모델 (멀티테넌트)
  db.py              엔진/세션
  security.py        PBKDF2 비밀번호, 서명 쿠키, CSRF
  i18n.py            한/영 UI·리포트 사전
  utils.py           KST/과금월/해시
  llm/               base(인터페이스) · openai · gemini · mock · pricing
  analysis/          citations · mentions · sentiment · analyze
  services/
    accounts.py      계정·클라이언트·프롬프트 세트·쿼터
    credits.py       크레딧/원가 하네스
    runner.py        측정 실행 오케스트레이션
    schedule.py      주간/일간 스케줄 계산·틱
    reports.py       스냅샷·리포트 생성·렌더
    freecheck.py     무료 진단
  web/
    app.py           FastAPI 팩토리
    routes_public.py 랜딩·요금제·무료진단·리포트 공유·인증·체크아웃
    routes_console.py 대시보드·클라이언트·설정·청구
    routes_api.py    REST v1·크론·Polar 웹훅
    charts.py        의존성 없는 인라인 SVG 차트
    deps.py / context.py / templating.py
  templates/         Jinja2 (base, landing, pricing, dashboard, client, report, …)
  static/            CSS·파비콘
scripts/
  seed_demo.py       데모 데이터
  cron_ping.py       Render Cron → 웹 서비스 핑
tests/               pytest 56 (격리·크레딧·파서·리포트·웹·스케줄러·비밀키·live)
Dockerfile · render.yaml · .env.example · DEPLOY_ANSWERRANK_KO.md
```

---

## 5. 테스트

```bash
python3 -m pytest                    # 54 passed, 2 live skipped
RUN_LIVE_TESTS=1 python3 -m pytest -m live   # 실제 키가 있을 때만 스모크
```

포함 범위:

- **멀티테넌트 격리**: 다른 대행사 클라이언트 조회/실행/리포트/삭제 404, API 키 스코프
- **크레딧 하네스**: 대행사 계정 전체 기준 호출·원가 상한 차단, 상한 도달 시 어댑터 호출 0회, 토큰/원가 누적, 플랜 마진 80%
- **파서**: 마크다운/본문/메타데이터 인용 추출·중복 제거, 자사/경쟁사/제3자 분류, 언급 순위, 한글 조사·영문 단어경계, 감성
- **리포트**: 지표·스냅샷, 한/영 렌더, 브랜딩 스냅샷 고정, 공유 링크, 키 미노출
- **웹**: 랜딩/요금제/한영 전환, CSRF, 가입·로그인·로그아웃, 클라이언트 생성·측정·리포트, 무료 진단 rate limit, Polar 체크아웃 리다이렉트, Polar 웹훅 서명, 크론 틱
- **비밀키**: 저장소 내 실제 키 패턴 0건, `.env.example` 플레이스홀더, API 키 마스킹

---

## 6. 환경변수

`.env.example` 참고. 주요 항목:

| 변수 | 설명 |
|---|---|
| `SECRET_KEY` | 세션/CSRF 서명 키 (운영 필수) |
| `DATABASE_URL` | 기본 SQLite. Postgres는 `postgresql+psycopg://...` (psycopg 추가 설치) |
| `OPENAI_API_KEY` / `GEMINI_API_KEY` | 공식 API 키. 없으면 데모 모드 |
| `FORCE_MOCK=1` | 키가 있어도 과금 없이 데모만 |
| `GEMINI_GROUNDING=1` | Gemini 공식 Search 그라운딩(인용 URL, 원가 증가) |
| `POLAR_CHECKOUT_STARTER/AGENCY/PRO` | Polar 체크아웃 링크 |
| `POLAR_WEBHOOK_SECRET` | Polar 웹훅 서명 키 (`polar_whs_...`) |
| `CRON_SECRET` | 스케줄러 틱 인증 |
| `FREE_CHECK_LIVE=1` | 무료 진단도 실제 API 사용(기본 데모) |

---

## 7. API 예시

```bash
curl -H "Authorization: Bearer $API_KEY" https://your-app.onrender.com/api/v1/clients
curl -H "Authorization: Bearer $API_KEY" https://your-app.onrender.com/api/v1/clients/1/metrics?days=30
curl -X POST -H "Authorization: Bearer $API_KEY" -H "Content-Type: application/json" \
  -d '{"prompt_set_id": 1}' https://your-app.onrender.com/api/v1/clients/1/run
```

API는 Pro 플랜에서만 열립니다(그 외 402). 키는 `/settings` 에서 확인·재발급합니다.

---

## 8. 법적·윤리 원칙

- OpenAI·Gemini **공식 API**만 호출합니다. 네이버 AI 브리핑/구글 AI 오버뷰 화면을 긁지 않습니다.
- Gemini의 Google Search 그라운딩은 공식 API 기능이며, 응답 메타데이터의 인용 URL을 사용합니다.
- 고객 데이터는 대행사별로 분리되고, 리포트는 추측 불가 토큰 링크로만 공개됩니다.
- AI 답변은 모델·시점에 따라 달라질 수 있으므로, 리포트에 측정 시각·모델명·해시를 함께 남깁니다.

배포 절차는 `DEPLOY_ANSWERRANK_KO.md` 를 참고하세요.
