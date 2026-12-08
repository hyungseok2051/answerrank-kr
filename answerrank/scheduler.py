"""스케줄 실행 CLI.

사용:
    python -m answerrank.scheduler tick            # due 스케줄 1회 실행
    python -m answerrank.scheduler tick --limit 5

Render Cron Job 예: `python -m answerrank.scheduler tick` (매시 정각)
"""
from __future__ import annotations

import argparse
import json
import sys

from .config import build_settings
from .db import init_db, make_engine, make_session_factory
from .i18n import translate
from .services.schedule import tick
from .utils import fmt_kst, utcnow


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AnswerRank KR scheduler")
    parser.add_argument("command", choices=["tick"], help="tick: 실행 예정 스케줄을 처리")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(argv)

    settings = build_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    session = session_factory()
    try:
        summaries = tick(session, settings=settings, now=utcnow(), limit=args.limit)
        session.commit()
        print(
            json.dumps(
                {
                    "ok": True,
                    "time_kst": fmt_kst(utcnow(), "%Y-%m-%d %H:%M:%S"),
                    "runs": [
                        {
                            "run_id": s.run_id,
                            "status": s.status,
                            "answer_count": s.answer_count,
                            "skipped_count": s.skipped_count,
                            "cost_usd": s.cost_usd,
                        }
                        for s in summaries
                    ],
                },
                ensure_ascii=False,
            )
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        print(json.dumps({"ok": False, "error": type(exc).__name__, "message": str(exc)[:300]}, ensure_ascii=False))
        return 1
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
