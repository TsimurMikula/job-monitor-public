import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
import requests

from jobbot.profile import Profile
from jobbot.scoring import GroqScorer, ScorerUnavailable
from jobbot.vacancy import Vacancy

KEY = "gsk_test_secret"
BIG, SMALL = "openai/gpt-oss-120b", "openai/gpt-oss-20b"
VACANCY = Vacancy(
    source="telegram", source_id="angular_jobs_feed/1", url="https://t.me/angular_jobs_feed/1",
    title="Senior Angular Developer", company="ACME", location="Минск", remote=True,
    text="Angular 17, RxJS. Удалёнка из Беларуси. Английский для чтения документации.",
    posted_at=datetime(2026, 10, 23, tzinfo=timezone(timedelta(hours=3))),
)
GOOD = json.dumps({
    "is_vacancy": {"answer": "yes", "quote": "Senior Angular Developer"},
    "stack": {"answer": "yes", "quote": "Angular 17, RxJS"},
    "level": {"answer": "yes", "quote": "Senior Angular Developer"},
    "location": {"answer": "yes", "quote": "Удалёнка из Беларуси"},
    "spoken_english": {"answer": "no", "quote": "Английский для чтения документации"},
    "summary": "Подходит.",
}, ensure_ascii=False)


class FakeResponse:
    def __init__(self, status=200, content=GOOD, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self._content = content

    def json(self):
        return {"choices": [{"message": {"content": self._content}}], "usage": {"total_tokens": 900}}


class FakeHttp:
    """Groq answers: a dict model -> list of FakeResponse / Exception, consumed in order."""

    def __init__(self, replies):
        self.replies = {m: list(r) for m, r in replies.items()}
        self.requests = []

    def post(self, url, headers, json, timeout):
        self.requests.append({"url": url, "headers": headers, "body": json})
        reply = self.replies[json["model"]].pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


PROFILE = Profile(frameworks=["Angular"], backend=["NestJS"], skills=[], learning=[], text="Профиль: Angular, Минск")


AI_PROFILE = Profile(frameworks=["Angular", "React"], backend=["NestJS", "Python"], skills=[], learning=[],
                     text="Профиль: вайбкодер, Минск")


def scorer(http, sleep=lambda s: None, profile=PROFILE):
    return GroqScorer(KEY, profiles={"angular": profile, "ai": AI_PROFILE}, http=http, sleep=sleep)


def test_scores_with_the_big_model_using_a_strict_schema():
    http = FakeHttp({BIG: [FakeResponse()]})

    a = scorer(http).score(VACANCY)

    assert a.verdict == "fit" and a.model == BIG
    req = http.requests[0]
    assert req["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert req["headers"]["Authorization"] == f"Bearer {KEY}"
    assert req["body"]["response_format"]["json_schema"]["strict"] is True
    prompt = json.dumps(req["body"]["messages"], ensure_ascii=False)
    assert "Профиль: Angular, Минск" in prompt and "Удалёнка из Беларуси" in prompt


@pytest.mark.parametrize("failure", [
    FakeResponse(status=500),
    FakeResponse(status=429, headers={"retry-after": "3600"}),
    FakeResponse(content="{broken"),
    requests.ConnectionError("reset"),
], ids=["5xx", "daily-limit", "invalid-json", "network"])
def test_falls_back_to_the_small_model(failure):
    http = FakeHttp({BIG: [failure], SMALL: [FakeResponse()]})

    a = scorer(http).score(VACANCY)

    assert a.model == SMALL


def test_both_models_down_means_unavailable_and_the_key_is_not_leaked():
    http = FakeHttp({BIG: [FakeResponse(status=503)], SMALL: [FakeResponse(status=401)]})

    with pytest.raises(ScorerUnavailable) as e:
        scorer(http).score(VACANCY)

    assert KEY not in str(e.value)
    assert "503" in str(e.value) and "401" in str(e.value)


def test_short_rate_limit_waits_and_retries_the_same_model():
    slept = []
    http = FakeHttp({BIG: [FakeResponse(status=429, headers={"retry-after": "7"}), FakeResponse()]})

    a = scorer(http, sleep=slept.append).score(VACANCY)

    assert a.model == BIG
    assert slept == [7.0]


def test_model_out_of_daily_limit_is_not_asked_again_this_run():
    http = FakeHttp({
        BIG: [FakeResponse(status=429, headers={"retry-after": "3600"})],
        SMALL: [FakeResponse(), FakeResponse()],
    })
    s = scorer(http)

    s.score(VACANCY)
    s.score(VACANCY)

    assert [r["body"]["model"] for r in http.requests] == [BIG, SMALL, SMALL]


def test_stack_question_follows_the_profile():
    http = FakeHttp({BIG: [FakeResponse()]})
    grown = Profile(frameworks=["Angular", "React"], backend=["NestJS", "Go"], skills=[], learning=[], text="")

    scorer(http, profile=grown).score(VACANCY)

    system = http.requests[0]["body"]["messages"][0]["content"]
    assert "Angular, React" in system and "NestJS, Go" in system


# --- two tracks: each vacancy is judged by the profile of its track ---

def reply(**answers):
    data = json.loads(GOOD)
    data.update(answers)
    return FakeResponse(content=json.dumps(data, ensure_ascii=False))


def test_ai_track_is_judged_by_its_own_profile_and_questions():
    http = FakeHttp({BIG: [FakeResponse()]})

    scorer(http).score(VACANCY, "ai")

    system = http.requests[0]["body"]["messages"][0]["content"]
    assert "Профиль: вайбкодер, Минск" in system and "Профиль: Angular, Минск" not in system
    assert "Angular, React, NestJS, Python" in system and "Claude Code" in system


def test_ai_track_leaves_required_python_to_the_owner_but_not_python_as_a_choice():
    http = FakeHttp({BIG: [FakeResponse(), FakeResponse()]})
    s = scorer(http)

    s.score(VACANCY, "ai")
    s.score(VACANCY, "angular")

    ai, angular = (r["body"]["messages"][0]["content"] for r in http.requests)
    assert "обязателен Python (уверенный или с коммерческим опытом)" in ai
    assert "Python как плюс или на выбор («Python либо TypeScript») — не исключение" in ai
    assert "«Уверенный Python», свои проекты" not in ai  # «уверенный» used to be a «yes»
    assert "обязателен Python" not in angular


def test_ai_track_answers_are_checked_by_its_own_reasons():
    vacancy = replace(VACANCY, text=VACANCY.text + " Бэкенд на Python")
    no = reply(stack={"answer": "no", "quote": "Бэкенд на Python"})

    assert scorer(FakeHttp({BIG: [no]})).score(vacancy, "ai").verdict == "maybe"
    assert scorer(FakeHttp({BIG: [no]})).score(vacancy, "angular").verdict == "no"


def test_tracks_share_the_rate_limit_and_the_spent_daily_limit():
    slept = []
    http = FakeHttp({BIG: [FakeResponse(), FakeResponse(status=429, headers={"retry-after": "3600"})],
                     SMALL: [FakeResponse(), FakeResponse()]})
    s = scorer(http, sleep=slept.append)

    s.score(VACANCY, "angular")
    s.score(VACANCY, "ai")
    s.score(VACANCY, "angular")

    assert [r["body"]["model"] for r in http.requests] == [BIG, BIG, SMALL, SMALL]
    assert slept and all(pause > 0 for pause in slept)
