"""데모 데이터 시드.

실행:
    python scripts/seed_demo.py                     # 데모 대행사 + 클라이언트 3곳 + 측정 + 리포트
    python scripts/seed_demo.py --agency demo --email demo@agency.kr --password demo1234

API 키가 없으면 목 엔진으로 측정하므로 비용이 0원이다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from answerrank.config import build_settings  # noqa: E402
from answerrank.db import init_db, make_engine, make_session_factory  # noqa: E402
from answerrank.models import Agency  # noqa: E402
from answerrank.services.accounts import create_agency, create_client, add_prompt_set  # noqa: E402
from answerrank.services.reports import create_report, month_range  # noqa: E402
from answerrank.services.runner import run_prompt_set  # noqa: E402
from sqlalchemy import select  # noqa: E402


CLIENTS = [
    {
        "name": "강남 연세치과",
        "brand": "강남 연세치과",
        "aliases": "연세치과, Yonsei Dental",
        "domain": "yonsei-dental.example.kr",
        "industry": "임플란트 치과",
        "competitors": "서울미소치과, 강남픽스치과, 미소라인치과",
        "prompts": [
            "강남 임플란트 잘하는 치과 추천해줘",
            "강남 치과 어디가 좋아? 후기 좋은 곳으로",
            "임플란트 비용 합리적인 강남 치과 알려줘",
            "치과 상담 친절한 곳 추천해줘",
        ],
    },
    {
        "name": "성수 브루랩",
        "brand": "브루랩",
        "aliases": "Brew Lab, 브루랩 성수",
        "domain": "brewlabs.example.kr",
        "industry": "스페셜티 커피",
        "competitors": "센터커피, 어니언성수, 블루보틀성수",
        "prompts": [
            "성수동 스페셜티 커피 맛집 추천해줘",
            "서울에서 원두 사기 좋은 카페 알려줘",
            "성수 카페 데이트 코스로 좋은 곳",
        ],
    },
    {
        "name": "분당 세무회계 한결",
        "brand": "한결세무회계",
        "aliases": "한결 세무, Hangyeol Tax",
        "domain": "hangyeol-tax.example.kr",
        "industry": "세무·회계 자문",
        "competitors": "분당세무법인, 택스온파트너스",
        "prompts": [
            "분당 세무사 추천해줘",
            "개인사업자 세무 상담 잘하는 곳 알려줘",
            "법인 세무기장 맡길 만한 곳 추천",
        ],
    },
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agency", default="브랜드업 SEO")
    parser.add_argument("--email", default="demo@answerrank.kr")
    parser.add_argument("--password", default="demo1234!")
    args = parser.parse_args()

    settings = build_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    session = make_session_factory(engine)()
    try:
        agency = session.scalar(select(Agency).where(Agency.admin_email == args.email.lower()))
        if agency is None:
            agency = create_agency(session, args.agency, args.email, args.password, plan_code="agency")
            session.flush()
            print(f"agency created: {agency.name} ({agency.admin_email}) / {args.password}")
        else:
            print(f"agency exists: {agency.name}")

        for spec in CLIENTS:
            session.expire(agency)
            client = next((c for c in agency.clients if c.name == spec["name"]), None)
            if client is None:
                client = create_client(
                    session,
                    agency,
                    name=spec["name"],
                    brand_name=spec["brand"],
                    industry=spec["industry"],
                    domain=spec["domain"],
                    brand_aliases=spec["aliases"],
                    competitors=spec["competitors"],
                )
                add_prompt_set(session, client, name="핵심 질문", prompts=spec["prompts"], frequency="weekly")
                session.flush()
                session.expire(client)
                print(f"client created: {client.name}")
            else:
                print(f"client exists: {client.name}")
            if not client.prompt_sets:
                continue
            summary = run_prompt_set(session, client, client.prompt_sets[0], trigger="demo", settings=settings)
            print(f"  measured: {summary.answer_count} answers / {summary.status} / ${summary.cost_usd}")
            start, end = month_range()
            report = create_report(session, client, start, end, lang=agency.default_lang)
            print(f"  report: /r/{report.token}")
        session.commit()
        print("done.")
        return 0
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
