"""규칙 기반 감성 분석 (한/영).

브랜드가 언급된 문맥(±160자)에서 긍정/부정 어휘를 세어 점수를 낸다.
LLM에게 감성을 다시 물어 원가를 쓰지 않고, 동일 기준을 모든 엔진·모든 기간에 적용한다.
"""
from __future__ import annotations

POSITIVE_WORDS = (
    "추천", "우수", "최고", "편리", "만족", "신뢰", "인기", "좋", "훌륭", "뛰어",
    "혁신", "전문", "안정", "친절", "합리", "가성비", "강점", "장점", "선호", "호평",
    "great", "excellent", "recommended", "popular", "reliable", "trusted", "best",
    "helpful", "strong", "positive", "well-regarded", "top-rated", "expert",
)
NEGATIVE_WORDS = (
    "실망", "불편", "비싸", "최악", "문제", "불만", "지연", "오류", "위험", "논란",
    "부정", "형편없", "별로", "아쉬", "단점", "약점", "후회", "과장", "주의", "피해",
    "expensive", "poor", "bad", "worst", "complaint", "delay", "issue", "problem",
    "risky", "negative", "disappointing", "avoid", "overpriced", "weakness",
)

NEGATORS = ("않", "없", "not ", "no ", "isn't", "doesn't", "don't")


def analyze_sentiment(text: str, brand_names: list[str]) -> tuple[str, float]:
    """(라벨, 점수). 라벨: positive | neutral | negative | absent."""
    from .mentions import brand_context_window

    if not text:
        return "absent", 0.0
    window = brand_context_window(text, brand_names).lower()
    if not window:
        return "absent", 0.0

    score = 0.0
    for word in POSITIVE_WORDS:
        if word in window:
            score += 1
    for word in NEGATIVE_WORDS:
        if word in window:
            # "문제 없다", "불편하지 않다" 같은 부정 표현은 감점하지 않는다.
            idx = window.find(word)
            tail = window[idx : idx + len(word) + 6]
            if any(neg in tail for neg in NEGATORS):
                continue
            score -= 1
    if score >= 1:
        return "positive", float(score)
    if score <= -1:
        return "negative", float(score)
    return "neutral", score
