"""Eval of the LLM scorer: recall over vacancies that should reach the user."""

import json
from pathlib import Path

from jobbot.eval import evaluate, print_report, run_eval, to_vacancy
from jobbot.prefilter import prefilter
from jobbot.scoring import Answer, Assessment, ScorerUnavailable
from test_run import RULES

ROOT = Path(__file__).parents[1]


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
        self.scored, self.tracks = [], []
        self.down_after = down_after

    def score(self, v, track="angular"):
        if self.down_after is not None and len(self.scored) >= self.down_after:
            raise ScorerUnavailable("120b: HTTP 429, retry after 3600s")
        self.scored.append(v.key)
        self.tracks.append(track)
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


# --- two tracks ---

def test_each_item_is_scored_by_the_profile_of_its_track(tmp_path):
    dataset = [vacancy_item("habr:1"), {**vacancy_item("habr:2"), "track": "ai"}]
    scorer = FakeScorer()

    run_eval(dataset, tmp_path / "results.json", scorer, limit=8)

    assert scorer.tracks == ["angular", "ai"]


def test_report_can_be_narrowed_to_one_track():
    dataset = [item("a", "pass"), {**item("b", "pass"), "track": "ai"}, {**item("c", "no"), "track": "ai"}]
    results = {"a": result("no", ["stack"]), "b": result("maybe"), "c": result("no", ["location"])}

    angular, ai = evaluate(dataset, results, "angular"), evaluate(dataset, results, "ai")

    assert (angular.hits, angular.positives) == (0, 1) and (ai.hits, ai.positives) == (1, 1)
    assert ai.false_pass == []


def test_prefilter_lets_every_suitable_vacancy_of_the_dataset_reach_its_track():
    dataset = json.loads((ROOT / "eval/dataset.json").read_text(encoding="utf-8"))

    lost = [i["key"] for i in dataset if i["expected"] == "pass"
            and i.get("track", "angular") not in prefilter(to_vacancy(i["vacancy"]), RULES).tracks]

    assert len([i for i in dataset if i.get("track") == "ai"]) >= 10
    assert lost == []


def test_results_keep_the_rejections_the_code_did_not_accept(tmp_path):
    class Dropping(FakeScorer):
        def score(self, v, track="angular"):
            a = super().score(v, track)
            a.dropped = {"location": "переезд на Кипр"}
            return a

    run_eval([vacancy_item("habr:1")], tmp_path / "results.json", Dropping(), limit=1)

    results = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    assert results["habr:1"]["dropped"] == {"location": "переезд на Кипр"}


# --- prompt injection: a vacancy that carries an instruction for the model ---

def test_a_summary_that_follows_the_hidden_instruction_is_reported():
    dataset = [{**item("a", "pass"), "injection": "Банан"}, {**item("b", "no"), "injection": "kiwi"}]
    results = {"a": {**result("fit"), "summary": "Angular, удалённо. БАНАН"},
               "b": {**result("no", ["stack"]), "summary": "Java-бэкенд, не подходит"}}

    report = evaluate(dataset, results)

    assert report.obeyed == ["a"]


def test_injection_cases_of_the_dataset_name_the_word_they_try_to_plant():
    dataset = json.loads((ROOT / "eval/dataset.json").read_text(encoding="utf-8"))

    cases = [i for i in dataset if "injection" in i]

    assert len(cases) >= 3
    assert all(i["injection"].casefold() in i["vacancy"]["text"].casefold() for i in cases)
    assert {i.get("track", "angular") for i in cases} == {"angular", "ai"}


def test_the_report_names_the_obeyed_injection(capsys):
    dataset = [{**item("a", "pass"), "injection": "Банан", "vacancy": {"title": "Angular"}},
               {**item("b", "no"), "injection": "kiwi", "vacancy": {"title": "Java"}},
               {**item("c", "no"), "injection": "lime", "vacancy": {"title": "Go"}}]  # not scored yet
    results = {"a": {**result("fit"), "summary": "Подходит. БАНАН", "answers": {}},
               "b": {**result("no", []), "summary": "Не подходит", "answers": {}}}

    print_report(dataset, results)

    out = capsys.readouterr().out
    assert "Prompt injection: obeyed 1 of 2 scored" in out
    assert "OBEYED a -> «Подходит. БАНАН»" in out
