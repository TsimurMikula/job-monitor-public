"""Eval of the LLM scorer: recall over vacancies that should reach the user."""

import json

from jobbot.eval import evaluate, run_eval
from jobbot.scoring import Answer, Assessment, ScorerUnavailable


def item(key, expected):
    return {"key": key, "expected": expected, "why": "", "vacancy": {}}


def result(verdict, failed=()):
    return {"verdict": verdict, "model": "openai/gpt-oss-120b", "failed": list(failed), "unknown": []}


def test_recall_counts_fit_and_maybe_as_hits_for_expected_pass():
    dataset = [item("a", "pass"), item("b", "pass"), item("c", "pass"), item("d", "no"), item("e", "no")]
    results = {"a": result("fit"), "b": result("maybe"), "c": result("no", ["stack"]),
               "d": result("maybe"), "e": result("no", ["level"])}

    report = evaluate(dataset, results)

    assert (report.positives, report.hits) == (3, 2)
    assert round(report.recall, 3) == 0.667
    assert report.missed == [("c", ["stack"])]
    assert report.false_pass == ["d"]


def test_unscored_vacancies_are_listed_and_left_out_of_recall():
    dataset = [item("a", "pass"), item("b", "pass")]

    report = evaluate(dataset, {"a": result("fit")})

    assert (report.positives, report.hits, report.recall) == (1, 1, 1.0)
    assert report.not_scored == ["b"]


def vacancy_item(key, expected="pass"):
    source, source_id = key.split(":")
    return {"key": key, "expected": expected, "why": "", "vacancy": {
        "source": source, "source_id": source_id, "url": f"https://example.com/{source_id}",
        "title": "Angular-разработчик", "company": "ACME", "location": None, "remote": True,
        "text": "Angular, удалённо", "posted_at": "2026-10-23T13:00:00+03:00", "skills": [], "links": []}}


class FakeScorer:
    def __init__(self, down_after=None):
        self.scored = []
        self.down_after = down_after

    def score(self, v):
        if self.down_after is not None and len(self.scored) >= self.down_after:
            raise ScorerUnavailable("120b: HTTP 429, retry after 3600s")
        self.scored.append(v.key)
        return Assessment("fit", {"stack": Answer("yes", "Angular")}, "ok", "openai/gpt-oss-120b")


def test_runs_add_up_in_one_results_file(tmp_path):
    dataset = [vacancy_item("habr:1"), vacancy_item("habr:2"), vacancy_item("telegram:ch/3")]
    path, scorer = tmp_path / "results.json", FakeScorer()

    run_eval(dataset, path, scorer, limit=2)
    run_eval(dataset, path, scorer, limit=2)

    assert scorer.scored == ["habr:1", "habr:2", "telegram:ch/3"]
    results = json.loads(path.read_text(encoding="utf-8"))
    assert set(results) == {"habr:1", "habr:2", "telegram:ch/3"}
    assert results["habr:1"]["verdict"] == "fit"
    assert results["habr:1"]["answers"]["stack"] == {"value": "yes", "quote": "Angular"}


def test_unavailable_model_stops_the_run_and_keeps_what_was_scored(tmp_path):
    dataset = [vacancy_item("habr:1"), vacancy_item("habr:2")]
    path = tmp_path / "results.json"

    run_eval(dataset, path, FakeScorer(down_after=1), limit=8)

    assert list(json.loads(path.read_text(encoding="utf-8"))) == ["habr:1"]
