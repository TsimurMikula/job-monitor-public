import json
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


def scorer(http, sleep=lambda s: None, profile=PROFILE):
    return GroqScorer(KEY, profile=profile, http=http, sleep=sleep)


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
