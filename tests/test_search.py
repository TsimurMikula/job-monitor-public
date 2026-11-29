from datetime import date, datetime, timedelta

from jobbot.applications import Application
from jobbot.search import board, card_id, card_keys, known, known_index, remember, text_path, window
from test_run import MINSK

NOW = datetime(2026, 10, 26, 12, 0, tzinfo=MINSK)
EMPTY = {"last_run": None, "vacancies": {}}


def card(url, company="ACME", title="Angular Developer"):
    return {"url": url, "company": company, "title": title}


# --- keys: the same ones the bot writes ---

def test_rabota_by_and_hh_are_one_vacancy():
    assert card_id("https://rabota.by/vacancy/123?from=search") == "hh:123"
    assert "url:hh:123" in card_keys("https://hh.ru/vacancy/123", "ACME", "Angular")


def test_linkedin_link_gives_the_bots_seen_key():
    keys = card_keys("https://www.linkedin.com/jobs/view/4312345/?trk=x", "ACME", "Angular Developer")

    assert {"url:linkedin:4312345", "linkedin:4312345", "ct:acme|angulardeveloper"} <= set(keys)
    assert card_id("https://www.linkedin.com/jobs/search/?currentJobId=4312345&f_WT=2") == "linkedin:4312345"


def test_sites_the_bot_does_not_read_get_an_id_from_the_link():
    assert card_id("https://getmatch.ru/vacancies/2024-angular?s=1") == "getmatch:2024"
    assert card_id("https://t.me/frontend_rabota/555") == "telegram:frontend_rabota/555"
    assert card_id("https://example.com/job/1").startswith("url:")
    assert text_path("https://hh.ru/vacancy/9").name == "hh-9.txt"


# --- what is known ---

def test_vacancy_the_bot_saw_is_known_by_seen_key_or_dups():
    state = {"seen": {"linkedin:1": "…", "habr:5": "…"},
             "dups": {"url:hh:7": {"telegram:x": "…"}, "ct:acme|angulardeveloper": {"habr": "…"},
                      "tx:abc": {"habr": "…"}}}
    index = known_index(EMPTY, [], state)

    assert known(card("https://www.linkedin.com/jobs/view/1/", "Other", "X"), index) == "бот"
    assert known(card("https://career.habr.com/vacancies/5", "Other", "X"), index) == "бот"
    assert known(card("https://rabota.by/vacancy/7", "Other", "X"), index) == "бот"
    assert known(card("https://getmatch.ru/vacancies/1", "ACME", "Angular developer!"), index) == "бот"
    assert known(card("https://getmatch.ru/vacancies/2", "ACME", "React Developer"), index) is None


def test_applied_vacancy_is_known_from_any_site():
    a = Application(id="x", date=date(2026, 10, 20), company="ACME", title="Angular Developer",
                    url="https://career.habr.com/vacancies/1", channel="habr")
    index = known_index(EMPTY, [a], None)

    assert known(card("https://www.linkedin.com/jobs/view/9/"), index) == "отклик 2026-10-20"


def test_second_search_skips_what_the_first_remembered():
    first = remember(EMPTY, [{**card("https://rabota.by/vacancy/3"), "verdict": "🤔"}], NOW)
    index = known_index(first, [], None)

    assert known(card("https://hh.ru/vacancy/3", "Other", "Y"), index) == "поиск 2026-10-26 🤔"
    assert known(card("https://jobs.devby.io/vacancies/8", "acme", "Angular  developer"), index)
    assert first["last_run"] == "2026-10-26T12:00:00+03:00"


def test_remember_forgets_after_60_days():
    old = {"last_run": None, "vacancies": {"hh:1": {"date": "2026-08-01", "url": "https://hh.ru/vacancy/1"}}}

    assert remember(old, [], NOW)["vacancies"] == {}


# --- freshness ---

def test_window_is_since_last_run_but_at_most_7_days():
    assert window(None, NOW) == NOW - timedelta(days=7)
    assert window(NOW - timedelta(days=1), NOW) == NOW - timedelta(days=1, hours=2)
    assert window(NOW - timedelta(days=30), NOW) == NOW - timedelta(days=7)


# --- the board (skill rabota) ---

def test_remember_keeps_card_fields_and_the_first_seen_date():
    c = {**card("https://rabota.by/vacancy/5"), "verdict": "✅", "net_min": 2000, "category": "склад", "place": ""}
    first = remember(EMPTY, [c], NOW - timedelta(days=3))
    again = remember(first, [{**c, "verdict": "🤔"}], NOW)["vacancies"]["hh:5"]

    assert again["date"] == "2026-10-23" and again["verdict"] == "🤔"
    assert again["net_min"] == 2000 and again["category"] == "склад" and "place" not in again


def test_board_shows_everything_suitable_ranked_by_category():
    def v(i, verdict, net, cat, day):
        return {**card(f"https://rabota.by/vacancy/{i}", title=f"T{i}"), "verdict": verdict, "net_min": net,
                "category": cat, "date": day}
    seen = {"last_run": "2026-10-26T10:00:00+03:00", "vacancies": {
        "1": v(1, "✅", 1600, "склад", "2026-10-20"), "2": v(2, "✅", 2300, "склад", "2026-10-26"),
        "3": v(3, "🤔", 3000, "склад", "2026-10-26"), "4": v(4, "✅", 1900, "охрана", "2026-10-24"),
        "5": v(5, "❌", 5000, "склад", "2026-10-26"), "6": v(6, "✅", 9999, "склад", "2026-09-01")}}
    text = board(seen, NOW.date(), days=21, top=2)
    top, rest = text.split("## Склад")

    assert top.index("T2") < top.index("T4") and "T1" not in top  # ✅ by income, top-2 only
    assert rest.index("T2") < rest.index("T1") < rest.index("T3") < rest.index("## Охрана")  # 🤔 after ✅
    assert "| ✅ 🆕 | [T2]" in text and "| ✅ | [T1]" in text
    assert "T5" not in text and "T6" not in text  # ❌ and older than 21 days are not on the board
