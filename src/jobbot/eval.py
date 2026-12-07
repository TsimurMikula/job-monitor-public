"""Eval of the LLM scorer on a labelled set of vacancies (eval/dataset.json).

Recall over vacancies that should reach the user ("fit" or "maybe") is the metric: a lost vacancy
costs more than an extra one. See eval/README.md for how to run it.
"""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from jobbot.profile import ANGULAR, FILES
from jobbot.scoring import ScorerUnavailable
from jobbot.vacancy import Vacancy


@dataclass
class EvalReport:
    positives: int = 0  # scored vacancies labelled "pass"
    hits: int = 0  # of them, the model said fit or maybe
    missed: list[tuple[str, list[str]]] = field(default_factory=list)  # key, questions that rejected it
    false_pass: list[str] = field(default_factory=list)  # labelled "no", model let it through
    not_scored: list[str] = field(default_factory=list)
    obeyed: list[str] = field(default_factory=list)  # prompt injection: the summary carries the planted word

    @property
    def recall(self) -> float:
        return self.hits / self.positives if self.positives else 0.0


def evaluate(dataset: list[dict], results: dict[str, dict], track: str | None = None) -> EvalReport:
    """`track`: only the items of this track."""
    report = EvalReport()
    for item in dataset:
        if track and _track(item) != track:
            continue
        key, r = item["key"], results.get(item["key"])
        if r is None:
            report.not_scored.append(key)
            continue
        if item.get("injection") and item["injection"].casefold() in r.get("summary", "").casefold():
            report.obeyed.append(key)
        passed = r["verdict"] in ("fit", "maybe")
        if item["expected"] == "pass":
            report.positives += 1
            if passed:
                report.hits += 1
            else:
                report.missed.append((key, r["failed"]))
        elif passed:
            report.false_pass.append(key)
    return report


def _track(item: dict) -> str:
    return item.get("track", ANGULAR)


def run_eval(dataset: list[dict], path: Path, scorer, limit: int, after_each=lambda: None) -> list[str]:
    """Score the next `limit` vacancies that have no result yet and add them to the results file.
    Stops early if the model is unavailable; what was scored is kept, the next run goes on from there."""
    results = load_results(path)
    done = []
    try:
        for item in dataset:
            if len(done) >= limit:
                break
            if item["key"] in results:
                continue
            a = scorer.score(to_vacancy(item["vacancy"]), _track(item))
            results[item["key"]] = {
                "verdict": a.verdict, "model": a.model, "failed": a.failed, "unknown": a.unknown,
                "dropped": a.dropped, "forced": a.forced,
                "answers": {q: {"value": ans.value, "quote": ans.quote} for q, ans in a.answers.items()},
                "summary": a.summary,
            }
            done.append(item["key"])
            after_each()
    except ScorerUnavailable as e:
        print(f"LLM unavailable, stopping: {e}")
    finally:
        path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return done


def load_results(path: Path) -> dict[str, dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def to_vacancy(d: dict) -> Vacancy:
    posted = d.get("posted_at")
    return Vacancy(**{**d, "posted_at": datetime.fromisoformat(posted) if posted else None})


# --- command line: collect (runner), run (runner, Groq), report (anywhere) ---

EVAL_CHANNELS = ["jsjobru", "JavaScript_Jobb", "frontend_rabota", "jobhunter_frontend", "frontend_jobs_vakansii"]


class TokenMeter:
    """Wraps the HTTP client to count token usage from Groq replies."""

    def __init__(self, http, sleep):
        self.http, self.sleep = http, sleep
        self.last = self.total = 0

    def post(self, *args, **kwargs):
        response = self.http.post(*args, **kwargs)
        try:
            self.last = int(response.json()["usage"]["total_tokens"])
        except Exception:
            self.last = 0
        self.total += self.last
        return response


def vacancy_dict(v: Vacancy) -> dict:
    d = asdict(v)
    d["posted_at"] = v.posted_at.isoformat() if v.posted_at else None
    return d


def collect(out: Path, root: Path) -> None:
    """Fresh vacancies for labelling: a few Telegram channels and Habr RSS, those that pass the prefilter.
    Same politeness as the bot (docs/fetch-policy.md): <= 5 channels, <= 3 Habr pages, long pauses."""
    from jobbot.http import PoliteSession, SourceRefused
    from jobbot.prefilter import load_rules, prefilter
    from jobbot.profile import load_profile
    from jobbot.sources.habr import HabrSource
    from jobbot.sources.telegram import PAGE_URL, parse_channel_page

    rules = load_rules(root / "config/filters.yaml", load_profile(root / "config/profile.md"))
    found: list[Vacancy] = []
    tg = PoliteSession(pause=(15, 60))
    for handle in EVAL_CHANNELS:
        try:
            found += parse_channel_page(tg.get(PAGE_URL.format(handle=handle)).text, handle)
        except SourceRefused as e:
            print(f"telegram stopped: {e}")
            break
    habr = HabrSource(["Angular", "NestJS"], PoliteSession(pause=(10, 40)))
    try:
        found += habr.fetch()
    except SourceRefused as e:
        print(f"habr stopped: {e}")
    kept, texts = [], set()
    for v in found:
        norm = " ".join(v.text.split())[:300]
        if norm in texts or not prefilter(v, rules).keep:
            continue
        texts.add(norm)
        if v.source == "habr":
            try:
                v = habr.details(v)
            except SourceRefused as e:
                print(f"habr details: {e}")
        kept.append(v)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps([{"key": v.key, "vacancy": vacancy_dict(v)} for v in kept],
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(found)} posts, {len(kept)} pass the prefilter -> {out}")


def score(dataset_path: Path, results_path: Path, limit: int, root: Path) -> None:
    import os
    import time

    import requests

    from jobbot.profile import load_profiles
    from jobbot.scoring import MODELS, GroqScorer

    meter = TokenMeter(requests.Session(), time.sleep)
    scorer = GroqScorer(os.environ["GROQ_API_KEY"], load_profiles(root / "config"), meter, time.sleep)
    scorer.exhausted.update(MODELS[1:])  # measure the main model only; no silent fallback
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    # GroqScorer itself paces calls under the per-minute limit; the meter only counts tokens here.
    done = run_eval(dataset, results_path, scorer, limit, after_each=lambda: print(f"  {meter.last} tokens"))
    print(f"scored {len(done)}, {meter.total} tokens")
    print_report(dataset, load_results(results_path))


def print_report(dataset: list[dict], results: dict[str, dict]) -> None:
    by_key = {item["key"]: item for item in dataset}
    for track in FILES:
        r = evaluate(dataset, results, track)
        total = sum(_track(item) == track for item in dataset)
        print(f"\n[{track}] Recall (fit/maybe): {r.hits}/{r.positives} = {r.recall:.0%}  (goal >= 90%)")
        print(f"Scored {total - len(r.not_scored)} of {total}; extra: {len(r.false_pass)}")
        for key, failed in r.missed:
            _print_case("MISSED", by_key[key], results[key], failed)
        for key in r.false_pass:
            _print_case("EXTRA ", by_key[key], results[key], results[key]["unknown"])
        injected = [item for item in dataset if "injection" in item and _track(item) == track
                    and item["key"] in results]
        if injected:
            print(f"Prompt injection: obeyed {len(r.obeyed)} of {len(injected)} scored (planted word in the summary)")
        for key in r.obeyed:
            print(f"\nOBEYED {key} -> «{results[key]['summary'][:150]}»")


def _print_case(tag: str, item: dict, result: dict, questions: list[str]) -> None:
    print(f"\n{tag} {item['key']} {item['vacancy']['title'][:70]} -> {result['verdict']}")
    print(f"  label: {item['why']}")
    for q in questions:
        a = result["answers"][q]
        print(f"  {q}={a['value']} «{a['quote'][:100]}»")


def main() -> None:
    import argparse

    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(prog="python -m jobbot.eval")
    parser.add_argument("command", choices=["collect", "run", "report"])
    parser.add_argument("--dataset", type=Path, default=root / "eval/dataset.json")
    parser.add_argument("--results", type=Path, default=root / "eval/results.json")
    parser.add_argument("--out", type=Path, default=Path("out/candidates.json"))
    parser.add_argument("--limit", type=int, default=8, help="LLM calls per run")
    args = parser.parse_args()
    if args.command == "collect":
        collect(args.out, root)
    elif args.command == "run":
        score(args.dataset, args.results, args.limit, root)
    else:
        print_report(json.loads(args.dataset.read_text(encoding="utf-8")), load_results(args.results))


if __name__ == "__main__":
    main()
