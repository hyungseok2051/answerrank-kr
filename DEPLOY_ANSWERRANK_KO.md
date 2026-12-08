# AnswerRank KR 배포 가이드 (한국어)

> 목표: **사업자등록 없이** Polar.sh USD 구독으로 바로 판매 가능한 상태까지 배포.
> 이 문서는 외부 배포를 대신 수행하지 않습니다. 아래 순서대로 실행하면 30~60분 안에 라이브됩니다.

---

## 0. 한눈에 보기

| 항목 | 선택 | 비용 |
|---|---|---|
| 호스팅 | Render Web Service (Starter, Singapore) | 월 $7 |
| DB | SQLite + Render Disk 1GB | 포함 |
| 스케줄러 | Render Cron Job → 웹 서비스의 `/api/internal/cron/tick` | 포함 |
| 결제 | Polar.sh USD 구독 (Merchant of Record) | 건당 수수료 |
| LLM | OpenAI + Gemini 공식 API | 사용량 (플랜 상한으로 통제) |
| 합계 | | **고정비 월 $7 + API 원가** |

마진은 플랜별 원가 상한으로 보장됩니다(Agency $199 매출 / 원가 상한 $38 → 80.9%).

---

## 1. 사전 준비

1. **GitHub 저장소** — 이 폴더(`work/answerrank-kr`)를 새 저장소 루트로 푸시합니다.
   `.env` 는 `.gitignore` 에 의해 제외됩니다.
2. **LLM API 키**
   - OpenAI: https://platform.openai.com/api-keys → `OPENAI_API_KEY`
   - Google AI Studio: https://aistudio.google.com/app/apikey → `GEMINI_API_KEY`
   - 권장 모델: `gpt-5-mini`, `gemini-3.5-flash-lite` (답변 1건 약 $0.003~0.01)
3. **Polar.sh 계정** — https://polar.sh (개인 계정으로 시작 가능, 사업자등록 불필요)
4. **Render 계정** — https://render.com (GitHub 연동)

---

## 2. 로컬 실행

```bash
cd work/answerrank-kr
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# .env 에 OPENAI_API_KEY / GEMINI_API_KEY 입력 (없으면 데모 모드)
uvicorn answerrank.main:app --reload
```

확인:

- `http://localhost:8000/healthz` → `{"ok":true,...}`
- `/free-check` → 무료 진단 1회
- `/signup` → 대행사 계정 → `/dashboard` → 클라이언트 추가 → `지금 측정`
- `/r/{token}` → 화이트라벨 리포트

데모 데이터:

```bash
python scripts/seed_demo.py
# demo@answerrank.kr / demo1234!
```

> **과금 없이 화면만 보고 싶으면** `.env` 에 `FORCE_MOCK=1`. 실제 키가 있어도 목 엔진만 씁니다.

테스트:

```bash
python3 -m pytest
# 54 passed, 2 skipped (live)
```

---

## 3. Docker 로 실행

```bash
docker build -t answerrank-kr .
docker run --rm -p 8000:8000 \
  -e SECRET_KEY="$(openssl rand -hex 32)" \
  -e DATABASE_URL="sqlite:////data/answerrank.db" \
  -e FORCE_MOCK=1 \
  -v "$PWD/data:/data" \
  answerrank-kr
```

- 컨테이너는 비루트 사용자(uid 10001)로 실행됩니다.
- SQLite 파일을 볼륨에 두지 않으면 재배포 시 데이터가 사라집니다.
- `/healthz` 헬스체크가 내장되어 있습니다.

---

## 4. Render 배포 (권장)

### 4-1. Blueprint (가장 빠름)

1. 저장소 루트에 이 폴더의 `render.yaml` 이 있는지 확인.
2. Render → **New → Blueprint** → 저장소 선택 → Apply.
3. 생성되는 리소스
   - `answerrank-kr` (Web, Starter, Disk `/var/data` 1GB)
   - `answerrank-scheduler` (Cron, 매시 정각)
4. 웹 서비스 → **Environment** 에서 값 입력:
   - `OPENAI_API_KEY`, `GEMINI_API_KEY`
   - `POLAR_CHECKOUT_STARTER`, `POLAR_CHECKOUT_AGENCY`, `POLAR_CHECKOUT_PRO`
   - `POLAR_WEBHOOK_SECRET`
   - `BASE_URL` = `https://<서비스>.onrender.com` (또는 커스텀 도메인)
   - `FORCE_MOCK` = `0` (실 API 사용 시)
5. 크론 서비스 → Environment:
   - `APP_URL` = 웹 서비스 URL
   - `CRON_SECRET` = 웹 서비스와 **같은 값** (Blueprint가 생성한 값을 복사)
6. 배포 후 확인
   ```bash
   curl https://<서비스>.onrender.com/healthz
   ```

### 4-2. 수동 생성

- **Web Service**: Runtime Python 3.12, Build `pip install -r requirements.txt`,
  Start `uvicorn answerrank.main:app --host 0.0.0.0 --port $PORT`, Health check `/healthz`
- **Disk**: name `answerrank-data`, mount `/var/data`, 1GB
- **Env**: `DATABASE_URL=sqlite:////var/data/answerrank.db`, `SECRET_KEY`(자동 생성 값),
  `APP_ENV=production`, `SECURE_COOKIES=1`, `CRON_SECRET`
- **Cron Job**: Runtime Python, Schedule `0 * * * *`,
  Command `python scripts/cron_ping.py`, Env `APP_URL`, `CRON_SECRET`

> Render 무료 플랜은 디스크를 지원하지 않습니다. 무료로 테스트만 하려면 `DATABASE_URL` 을
> 기본값으로 두되, 재배포 시 데이터가 초기화됩니다.

### 4-3. Postgres 로 옮기고 싶을 때

1. `requirements.txt` 에 `psycopg[binary]` 추가
2. `DATABASE_URL=postgresql+psycopg://user:pass@host/db`
3. 재배포 → 시작 시 테이블 자동 생성(`create_all`)

현재 JSON 컬럼은 SQLite/Postgres 모두에서 동작합니다.

---

## 5. Polar.sh 설정 (사업자등록 없이 판매하는 핵심)

Polar는 **Merchant of Record** 로서 카드 결제·영수증·부가세(VAT/GST)를 대행합니다.
따라서 국내 사업자등록·통신판매업 신고 없이도 해외/국내 고객에게 USD 구독을 판매할 수 있습니다.

### 5-1. 상품 3개 만들기

Polar Dashboard → Products → New Product:

| 상품명 | 가격 | 결제 주기 | 메타데이터 |
|---|---|---|---|
| Starter | $59 | monthly | `plan = starter` |
| Agency | $199 | monthly | `plan = agency` |
| Agency Pro | $399 | monthly | `plan = pro` |

- **Metadata** 에 `plan` 키를 반드시 넣으세요. 웹훅이 이 값으로 플랜을 매핑합니다.
- 상품 설명에 포함할 것: "Official LLM APIs only. Cancel anytime."

### 5-2. 체크아웃 링크

각 상품 → **Checkout Link** 생성 → URL 복사:

```
POLAR_CHECKOUT_STARTER=https://buy.polar.sh/polar_cl_...
POLAR_CHECKOUT_AGENCY=https://buy.polar.sh/polar_cl_...
POLAR_CHECKOUT_PRO=https://buy.polar.sh/polar_cl_...
```

이 값이 설정되면 `/pricing` 의 "시작하기" → `/checkout/{plan}` → 이메일 입력 → Polar 결제 페이지로 이동합니다.
(설정 전에는 리드 수집 폼으로 동작하고 DB `leads` 에 저장됩니다.)

### 5-3. 웹훅

Polar Dashboard → Settings → Webhooks → Add Endpoint:

- URL: `https://<서비스>/api/webhooks/polar`
- Events: `subscription.created`, `subscription.active`, `subscription.updated`,
  `subscription.canceled`, `subscription.revoked`
- Secret: `polar_whs_...` → Render 의 `POLAR_WEBHOOK_SECRET` 에 입력

동작:
- `subscription.created/active/updated` → `customer.email` 로 대행사를 찾아 `plan_code` 갱신
- `subscription.canceled/revoked` → `starter` 로 다운그레이드
- 서명은 `webhook-id.timestamp.body` HMAC-SHA256(v1) 로 검증하며, 실패 시 401

### 5-4. 테스트

1. Polar 테스트 모드에서 본인 이메일로 구독 생성 (대행사 계정과 **같은 이메일** 사용)
2. `/billing` 에서 플랜이 바뀌는지 확인
3. Polar Customer Portal 링크를 고객에게 안내 (결제·영수증·해지 셀프서비스)

---

## 6. 스케줄러

- Render Cron Job 이 매시 `python scripts/cron_ping.py` 실행 →
  `POST /api/internal/cron/tick` (헤더 `X-Cron-Secret`)
- 서버는 `next_run_at <= now` 인 스케줄만 실행하고 다음 실행 시각을 다시 계산합니다.
- 수동 실행:
  ```bash
  curl -X POST https://<서비스>/api/internal/cron/tick -H "X-Cron-Secret: $CRON_SECRET"
  ```
- 로컬 CLI:
  ```bash
  python -m answerrank.scheduler tick
  ```

스케줄은 클라이언트의 프롬프트 세트 생성 시 자동으로 만들어집니다(주 1회/매일, 매주 월요일 09:00 KST).

---

## 7. 무료 진단 (`/free-check`) 운영

- 기본은 **데모 모드**(비용 0원). 실제 측정을 원하면 `FREE_CHECK_LIVE=1`.
- IP당 하루 3회 제한(`FREE_CHECK_DAILY_IP_LIMIT`).
- 결과는 추측 불가 토큰 링크(`/free-check/r/{token}`)로 공유됩니다.
- 네이버 블로그 3곳 글 하단에 `https://<도메인>/free-check` 링크를 넣어 유입을 만드세요.

> `FREE_CHECK_LIVE=1` 이면 무료 진단도 원가가 발생합니다. 3질문 × 2엔진 ≈ $0.02/건.
> 하루 100건이면 월 $60 수준이므로, 유입이 늘면 IP 제한을 낮추거나 데모 모드를 유지하세요.

---

## 8. 보안·운영 체크리스트

- [ ] `SECRET_KEY` 32바이트 랜덤 (Render `generateValue`)
- [ ] `SECURE_COOKIES=1` (HTTPS)
- [ ] `CRON_SECRET` 웹/크론 동일, 외부 노출 금지
- [ ] LLM 키는 저장소·로그에 없음 (`pytest tests/test_secrets.py`)
- [ ] 정기 백업: `/var/data/answerrank.db` 를 주 1회 다운로드
  (Render Shell: `sqlite3 /var/data/answerrank.db ".backup /var/data/backup.db"` 후 다운로드)
- [ ] `/settings` 에서 대행사 로고·컬러·푸터·기본 리포트 언어 설정
- [ ] 리포트 공유 링크는 토큰을 아는 사람만 열람 (검색엔진 `robots.txt` 차단)

---

## 9. 비용·한도

| 항목 | 금액 |
|---|---|
| Render Web Starter | $7/월 |
| Render Cron | 포함 |
| Polar 수수료 | 상품별 수수료 (대시보드 확인) |
| LLM 원가 | 플랜 상한: $10 / $38 / $75 (월) |

- 한도에 닿으면 서버가 **API를 호출하지 않고** 건너뜁니다(`Run.status=capped`).
- `/billing` 에서 클라이언트별 원가·호출·예상 마진을 확인할 수 있습니다.

---

## 10. 세금계산서가 필요한 법인 고객

Polar는 USD 카드결제·영수증을 제공하지만, 한국 법인이 요구하는 **세금계산서**는 발행하지 않습니다.
필요해질 때:

1. 개인/법인 사업자등록 (홈택스, 무료)
2. 국내 PG(토스페이먼츠·포트원 등) 심사 1~2주
3. `.env` 의 `PG_PROVIDER`, `PG_CHECKOUT_URL` 설정 후 `/pricing` 의 "도입 상담" 링크를 PG 결제로 교체
4. `leads` 테이블의 상담 리드를 수동으로 계약 전환

그 전까지는 Polar USD 결제만으로 글로벌 대행사·프리랜서를 판매 대상으로 삼습니다.

---

## 11. 문제 해결

| 증상 | 원인/해결 |
|---|---|
| `/healthz` 는 OK인데 측정이 안 됨 | `FORCE_MOCK=1` 이거나 키 미설정. `/dashboard` 상단 데모 안내 확인 |
| `status=capped` | 플랜 호출/원가 상한 도달. `/billing` 확인 또는 플랜 업그레이드 |
| OpenAI 400/404 | 모델명 확인(`OPENAI_MODEL`). 키 권한/잔액 확인 |
| Gemini 400 | `GEMINI_MODEL` 확인, 그라운딩 사용 시 리전/권한 확인 |
| 리포트에 데이터 없음 | 측정 기간(이번 달/30일)에 측정이 없음 → `지금 측정` 실행 |
| 로그인 후 바로 로그아웃 | `SECRET_KEY` 가 재시작마다 바뀜 → 고정값 설정 |
| Polar 결제 후 플랜 안 바뀜 | 웹훅 URL/시크릿, `customer.email` 과 대행사 이메일 일치, 상품 metadata `plan` 확인 |
| CSRF 오류 | 폼에 `csrf_token` 누락 또는 쿠키 차단. 새로고침 후 재시도 |

---

## 12. 아직 하지 않은 것 (의도적)

- **외부 배포는 수행하지 않았습니다.** 위 절차로 직접 배포하세요.
- 이메일 자동 발송(리포트 메일) 미구현 — 현재는 공유 링크를 직접 전달.
- 서버사이드 PDF 생성 미구현 — 리포트의 `인쇄 / PDF 저장` 버튼(브라우저 인쇄)으로 PDF를 만듭니다.
- Anthropic/xAI 엔진 — `llm/` 에 어댑터를 추가하면 바로 연결됩니다(플랜 `engines` 확장).
- **긴 측정 작업의 타임아웃**: 콘솔의 `지금 측정` 은 백그라운드로 실행되어 응답 타임아웃을 피합니다.
  REST API(`POST /api/v1/clients/{id}/run`)는 동기 실행이므로, 프롬프트가 20개를 넘으면
  Background Worker/큐 도입을 권장합니다(Render HTTP 타임아웃 약 100초).
