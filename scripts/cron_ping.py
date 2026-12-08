"""Render Cron Job 용 핑 스크립트.

웹 서비스의 /api/internal/cron/tick 을 호출해 예약 측정을 실행한다.
환경변수: APP_URL (예: https://answerrank-kr.onrender.com), CRON_SECRET
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


def main() -> int:
    base = (os.environ.get("APP_URL") or "").rstrip("/")
    secret = os.environ.get("CRON_SECRET") or ""
    if not base or not secret:
        print(json.dumps({"ok": False, "error": "APP_URL and CRON_SECRET are required"}))
        return 2
    request = urllib.request.Request(
        f"{base}/api/internal/cron/tick",
        method="POST",
        headers={"X-Cron-Secret": secret, "Content-Type": "application/json"},
        data=b"{}",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            body = response.read().decode("utf-8", errors="replace")
            print(body[:2000])
            return 0 if response.status < 400 else 1
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read()[:500].decode('utf-8', errors='replace')}")
        return 1
    except urllib.error.URLError as exc:
        print(f"network error: {exc.reason}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
