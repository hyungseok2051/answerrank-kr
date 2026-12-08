"""환경 설정. 비밀키는 환경변수/.env 에서만 읽고 코드·템플릿·로그에 남기지 않는다."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path | None = None) -> None:
    """의존성 없는 최소 .env 로더 (이미 설정된 환경변수는 덮어쓰지 않음)."""
    env_path = path or (BASE_DIR / ".env")
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "y"}


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    app_name: str = "AnswerRank KR"
    env: str = "development"
    base_url: str = "http://localhost:8000"

    # 세션/CSRF 서명 키. 미설정 시 프로세스 임시 키(재시작하면 로그아웃).
    secret_key: str = ""
    database_url: str = "sqlite:///./answerrank.db"

    # 공식 LLM API 키 (선택). 없으면 자동으로 목(mock) 엔진으로 동작.
    openai_api_key: str = ""
    gemini_api_key: str = ""
    openai_model: str = "gpt-5-mini"
    gemini_model: str = "gemini-3.5-flash-lite"
    # Gemini 공식 Google Search 그라운딩(인용 URL 수집). 공식 API 기능이며 스크래핑이 아니다.
    gemini_grounding: bool = False
    llm_timeout_s: float = 45.0
    force_mock: bool = False

    # 원가/한도 하네스
    fx_krw_per_usd: float = 1390.0

    # 운영
    cron_secret: str = ""
    session_cookie: str = "ar_session"
    secure_cookies: bool = False

    # 결제 훅 (Polar USD 카드결제 / 국내 PG)
    polar_checkout_starter: str = ""
    polar_checkout_agency: str = ""
    polar_checkout_pro: str = ""
    polar_webhook_secret: str = ""
    pg_provider: str = ""
    pg_checkout_url: str = ""

    # 무료 진단
    free_check_live: bool = False
    free_check_daily_ip_limit: int = 3


def build_settings(overrides: dict | None = None) -> Settings:
    _load_dotenv()
    values = dict(
        app_name=os.environ.get("APP_NAME", "AnswerRank KR").strip() or "AnswerRank KR",
        env=os.environ.get("APP_ENV", "development"),
        base_url=os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/"),
        secret_key=os.environ.get("SECRET_KEY", "").strip() or secrets.token_urlsafe(32),
        database_url=os.environ.get("DATABASE_URL", "sqlite:///./answerrank.db"),
        openai_api_key=os.environ.get("OPENAI_API_KEY", "").strip(),
        gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
        openai_model=os.environ.get("OPENAI_MODEL", "gpt-5-mini").strip(),
        gemini_model=os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        gemini_grounding=_bool("GEMINI_GROUNDING", False),
        llm_timeout_s=_float("LLM_TIMEOUT_S", 45.0),
        force_mock=_bool("FORCE_MOCK", False),
        fx_krw_per_usd=_float("FX_KRW_PER_USD", 1390.0),
        cron_secret=os.environ.get("CRON_SECRET", "").strip(),
        secure_cookies=_bool("SECURE_COOKIES", False),
        polar_checkout_starter=os.environ.get("POLAR_CHECKOUT_STARTER", "").strip(),
        polar_checkout_agency=os.environ.get("POLAR_CHECKOUT_AGENCY", "").strip(),
        polar_checkout_pro=os.environ.get("POLAR_CHECKOUT_PRO", "").strip(),
        polar_webhook_secret=os.environ.get("POLAR_WEBHOOK_SECRET", "").strip(),
        pg_provider=os.environ.get("PG_PROVIDER", "").strip(),
        pg_checkout_url=os.environ.get("PG_CHECKOUT_URL", "").strip(),
        free_check_live=_bool("FREE_CHECK_LIVE", False),
        free_check_daily_ip_limit=_int("FREE_CHECK_DAILY_IP_LIMIT", 3),
    )
    if overrides:
        values.update({k: v for k, v in overrides.items() if v is not None})
    if not values.get("secret_key"):
        values["secret_key"] = secrets.token_urlsafe(32)
    return Settings(**values)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return build_settings()
