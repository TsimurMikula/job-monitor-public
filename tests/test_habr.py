from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jobbot.http import SourceRefused
from jobbot.sources.habr import HabrSource, parse_habr_rss, parse_habr_vacancy
from jobbot.vacancy import Vacancy

FIXTURE = Path(__file__).parent / "fixtures" / "raw" / "habr" / "rss_angular.xml"
MSK = timezone(timedelta(hours=3))


def test_parses_every_item_from_saved_rss():
    vacancies = parse_habr_rss(FIXTURE.read_text(encoding="utf-8"))

    assert len(vacancies) == 8
    first = vacancies[0]
    assert first.key == "habr:1000168612"
    assert first.url == "https://career.habr.com/vacancies/1000168612"
    assert first.title == "Angular-разработчик"
    assert first.company == "Top Selection"
    assert first.location is None
    assert first.remote is True
    assert first.skills == ["senior", "JavaScript"]
    assert first.posted_at == datetime(2026, 10, 23, 10, 44, 40, tzinfo=MSK)


def test_reads_city_from_title_and_office_only_flag():
    vacancies = parse_habr_rss(FIXTURE.read_text(encoding="utf-8"))

    fullstack, dotnet = vacancies[1], vacancies[2]
    assert fullstack.title == "Fullstack-разработчик"
    assert fullstack.location == "Санкт-Петербург"
    assert fullstack.remote is True
    assert fullstack.skills == ["Node.js", "TypeScript", "RESTfulAPI", "Angular"]
    assert dotnet.title == ".NET разработчик (Новосибирск, офис)"
    assert dotnet.location == "Новосибирск"
    assert dotnet.remote is False
    assert dotnet.skills == ["middle", "C#", ".NETCore", "Entityframework", "RabbitMQ"]


def _page(vacancy_id: str) -> str:
    return (FIXTURE.parent / f"vacancy_{vacancy_id}.html").read_text(encoding="utf-8")


def test_reads_full_description_from_vacancy_page():
    text = parse_habr_vacancy(_page("1000168612"))

    assert "Квалификация: Senior" in text
    assert "Опыт работы не менее 5 лет;" in text
    assert "Практический опыт разработки на Angular с использованием TypeScript;" in text
    assert "<" not in text


def test_full_description_keeps_list_items_on_separate_lines():
    lines = parse_habr_vacancy(_page("1000168967")).splitlines()

    assert "Основные задачи" in lines
    assert "Разрабатывать и поддерживать backend продукта ИИ-роутер на TypeScript" in lines


class FakeHttp:
    """Serves saved vacancy pages by id; ids in `refuse` answer like a blocked site."""

    def __init__(self, refuse=()):
        self.refuse = set(refuse)
        self.calls = []

    def get(self, url, referer=None):
        self.calls.append((url, referer))
        vacancy_id = url.rsplit("/", 1)[1]
        if vacancy_id in self.refuse:
            raise SourceRefused(f"HTTP 403 on {url}")
        return type("Response", (), {"text": _page(vacancy_id)})


def _rss_vacancy(vacancy_id: str) -> Vacancy:
    return Vacancy(source="habr", source_id=vacancy_id, url=f"https://career.habr.com/vacancies/{vacancy_id}",
                   title="Angular-разработчик", company="Top Selection", location=None, remote=True,
                   text="Требуемые навыки: senior, JavaScript. Можно удалённо", posted_at=None)


def test_details_add_full_description_to_rss_text():
    http = FakeHttp()
    source = HabrSource(["Angular"], http)

    v = source.details(_rss_vacancy("1000168612"))

    assert v.text.startswith("Требуемые навыки: senior, JavaScript. Можно удалённо")
    assert "Опыт работы не менее 5 лет;" in v.text
    url, referer = http.calls[0]
    assert url == "https://career.habr.com/vacancies/1000168612"
    assert referer and referer.startswith("https://career.habr.com/vacancies")


def test_details_open_at_most_three_pages_per_run():
    http = FakeHttp()
    source = HabrSource(["Angular"], http)

    results = [source.details(_rss_vacancy("1000168612")) for _ in range(4)]

    assert len(http.calls) == 3
    assert results[3].text == "Требуемые навыки: senior, JavaScript. Можно удалённо"


def test_details_stop_after_the_site_refuses():
    http = FakeHttp(refuse={"1000168967"})
    source = HabrSource(["Angular"], http)

    with pytest.raises(SourceRefused):
        source.details(_rss_vacancy("1000168967"))
    after = source.details(_rss_vacancy("1000168612"))

    assert len(http.calls) == 1
    assert "Опыт работы" not in after.text
