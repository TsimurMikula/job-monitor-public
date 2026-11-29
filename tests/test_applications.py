from datetime import date, datetime, timedelta

from jobbot.applications import (
    Application, add_business_days, applied_index, due_reminders, load_applications, send_reminders,
)
from jobbot.dedup import dedup_keys
from jobbot.run import RunReport, run_once
from jobbot.state import State
from jobbot.vacancy import Vacancy
from test_run import MINSK, RULES, FakeSender, FakeSource, bootstrapped_state, vacancy


def app(**overrides):
    fields = dict(id="2026-10-23-acme-angular", date=date(2026, 10, 23), company="ACME",
                  title="Angular developer", url="https://career.habr.com/vacancies/1", channel="habr")
    return Application(**{**fields, **overrides})


def at(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=MINSK)


# --- business days ---

def test_six_business_days_skip_the_weekend():
    assert add_business_days(date(2026, 10, 23), 6) == date(2026, 11, 2)  # Fri -> Mon after next


def test_six_business_days_skip_a_belarus_holiday():
    assert add_business_days(date(2026, 12, 21), 6) == date(2026, 12, 30)  # 25.12 is a day off


# --- reminders ---

def test_reminder_is_due_on_the_followup_day_not_before():
    a = app()  # followup_at defaults to 02.11

    assert due_reminders([a], {}, date(2026, 10, 30)) == []
    assert due_reminders([a], {}, date(2026, 11, 2)) == [a]


def test_no_reminder_when_muted_or_answered():
    apps = [app(id="m", mute=True), app(id="r", status="replied"), app(id="x", status="rejected")]

    assert due_reminders(apps, {}, date(2026, 12, 1)) == []


def test_one_reminder_per_followup_date_and_at_most_two_per_application():
    a = app()
    state, sender = State(), FakeSender()

    send_reminders([a], state, sender, at(date(2026, 11, 2)), RunReport())
    send_reminders([a], state, sender, at(date(2026, 11, 3)), RunReport())
    assert len(sender.sent) == 1  # same followup date: not again

    assert "«повторное ACME»" in sender.sent[0]

    a.followup_at = date(2026, 11, 10)  # the owner sent a follow-up letter
    send_reminders([a], state, sender, at(date(2026, 11, 10)), RunReport())
    assert len(sender.sent) == 2
    assert "«отказ ACME»" in sender.sent[1] and "«повторное" not in sender.sent[1]  # one follow-up only

    a.followup_at = date(2026, 11, 18)
    send_reminders([a], state, sender, at(date(2026, 11, 18)), RunReport())
    assert len(sender.sent) == 2  # two reminders are enough


def test_failed_send_leaves_the_reminder_for_the_next_run():
    a = app()
    state, report = State(), RunReport()

    send_reminders([a], state, FakeSender(fail_on=("ACME",)), at(date(2026, 11, 2)), report)
    assert state.reminded == {} and report.errors

    sender = FakeSender()
    send_reminders([a], state, sender, at(date(2026, 11, 2)), RunReport())
    assert len(sender.sent) == 1 and "ACME" in sender.sent[0]


def test_tracker_file_is_read_and_missing_file_is_empty(tmp_path):
    path = tmp_path / "applications.yaml"
    assert load_applications(path) == []

    path.write_text(
        "applications:\n"
        "  - id: 2026-10-23-acme-angular\n    date: 2026-10-23\n    company: ACME\n"
        "    title: Angular developer\n    url: https://career.habr.com/vacancies/1\n    channel: habr\n"
        "    keys: ['url:habr:1']\n",
        encoding="utf-8",
    )
    [a] = load_applications(path)
    assert a.followup_at == date(2026, 11, 2) and a.status == "sent" and a.keys == ["url:habr:1"]


# --- "already applied" ---

def test_linkedin_search_link_and_view_link_give_the_same_key():
    def keys(url):
        return [k for k in dedup_keys(Vacancy("x", "1", url, "t", None, None, None, "", None)) if k.startswith("url:")]

    assert keys("https://www.linkedin.com/jobs/search/?currentJobId=4012345678&keywords=angular") == \
        keys("https://www.linkedin.com/jobs/view/angular-developer-at-acme-4012345678") == ["url:linkedin:4012345678"]


def test_vacancy_already_applied_to_is_marked_in_the_message():
    applied = app(keys=["url:habr:1000168612"], status="interview")
    reposted = Vacancy(
        source="telegram", source_id="jsdevjob/1", url="https://t.me/jsdevjob/1", title="Angular-разработчик",
        company=None, location=None, remote=True, text="", posted_at=at(date(2026, 10, 30)),
        links=["https://career.habr.com/vacancies/1000168612"],
    )
    state, sender = bootstrapped_state("telegram"), FakeSender()

    run_once([FakeSource("telegram", [reposted, vacancy("2")])], state, sender, RULES, at(date(2026, 10, 30)),
             applied=applied_index([applied]))

    marked = [m for m in sender.sent if "Уже откликался" in m]
    assert len(marked) == 1 and "t.me/jsdevjob/1" in marked[0] and "23.10" in marked[0]
    assert "собеседование" in marked[0]
