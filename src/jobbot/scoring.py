"""LLM assessment of a vacancy against the candidate profile (config/profile.md)."""

import json
import re
from dataclasses import dataclass, field

import requests

from jobbot.profile import Profile

QUESTIONS = ("is_vacancy", "stack", "level", "location", "spoken_english")
VALUES = ("yes", "no", "unknown")
WHOLE_TEXT = {"is_vacancy"}  # judged on the whole post: may reject without a quote
BAD = {"is_vacancy": "no", "stack": "no", "level": "no", "location": "no", "spoken_english": "yes"}  # any of these rejects
# A rejection counts only if its quote names the reason: another technology, Junior/Lead or 6+ years, a format or
# country that excludes the candidate, spoken English. The model tends to reject on a bare city ("Location: Москва"),
# "1–3 года" or "fullstack" alone; the user prefers an extra "maybe" to a lost vacancy (see eval/).
GROUNDS = {
    "stack": re.compile(
        r"react|vue|svelte|nuxt|\bnext|\bqt\b|java|kotlin|swift|\.net|c#|asp|python|django|flask|fastapi|php|"
        r"laravel|symfony|wordpress|bitrix|битрикс|\bgo\b|golang|ruby|rails|rust|scala|elixir|c\+\+|\b1[cс]\b|"
        r"delphi|salesforce|shopify|unity|unreal|solidity|backend|back-end|бэкенд|бекенд|серверн|\bqa\b|"
        r"тестиров|автотест|mobile|мобильн|\bios\b|android|flutter|devops|\bsre\b|data|данных|\bml\b|"
        r"analyst|аналитик|design|дизайн|embedded", re.I),
    "level": re.compile(
        r"junior|джун|младш|стаж|intern|trainee|student|студент|без опыта|lead|лид\b|тимлид|техлид|архитект|architect|"
        r"руковод|head|principal|staff|\bcto\b|директор|"
        r"(?:от|не менее|минимум|более|больше|свыше|at least|minimum|over|more than)\s*(?:[6-9]|[1-9]\d)\b|"
        r"(?:более|больше|свыше|over|more than)\s*5\b|(?<![\d\-–])(?:[6-9]|[1-9]\d)\s*\+", re.I),
    "location": re.compile(  # office/hybrid is handled in _grounded: it counts only without a remote option
        r"переезд|релок|relocat|резидент|resident|"
        r"граждан|citizen|виз[аы]|visa|территори|прожива|only|только|"
        r"\bРФ\b|росси|russia|\bЕС\b|\bEU\b|европ|europe|США|\bUSA\b|\bUS\b|\bUK\b|великобритан|united kingdom", re.I),
    "spoken_english": re.compile(
        r"разговорн|устн|созвон|звон|общени|коммуникац|собеседован|интервью|совещани|митинг|"
        r"speak|spoken|verbal|communicat|call|meeting|interview|fluent|свободн\w*\s+(?:англ|владени)|"
        r"\bB2|\bC1|\bC2|upper|advanced|native|международн|international|англоязычн", re.I),
}


class InvalidAnswer(Exception):
    """The model's reply does not match the schema."""


@dataclass
class Answer:
    value: str  # yes / no / unknown
    quote: str


@dataclass
class Assessment:
    verdict: str  # fit / maybe / no
    answers: dict[str, Answer]
    summary: str
    model: str
    failed: list[str] = field(default_factory=list)  # questions that rejected the vacancy
    unknown: list[str] = field(default_factory=list)  # questions the vacancy does not answer
    fallback_why: str | None = None  # why the main model did not answer (when the fallback did)


def parse_assessment(raw: str, text: str, model: str) -> Assessment:
    data = _validated(raw)
    haystack = _norm(text)
    answers = {}
    for q in QUESTIONS:
        value, quote = data[q]["answer"], data[q]["quote"]
        parts = _quote_parts(quote)
        if not (parts and all(_norm(p) in haystack for p in parts)):
            quote = ""  # the model invented it
            if value == BAD[q] and q not in WHOLE_TEXT:
                value = "unknown"  # never reject on an unproven claim
        elif value == BAD[q] and q in GROUNDS and not any(_grounded(q, p) for p in parts):
            value = "unknown"  # the quote is real but says nothing on the point (a bare city, "English B1")
        answers[q] = Answer(value, quote)
    failed = [q for q in QUESTIONS if answers[q].value == BAD[q]]
    unknown = [q for q in QUESTIONS if answers[q].value == "unknown"]
    verdict = "no" if failed else "maybe" if unknown else "fit"
    return Assessment(verdict, answers, data["summary"], model, failed, unknown)


_OFFICE = re.compile(r"офис|office|on-?site|гибрид|hybrid", re.I)
_REMOTE = re.compile(r"удал[её]н|remote|дистанц", re.I)
_MINSK = re.compile(r"минск|minsk", re.I)


def _grounded(q: str, quote: str) -> bool:
    """Does the quote name a reason to reject on question q?"""
    if q == "location" and _MINSK.search(quote):
        return False  # the candidate lives in Minsk: an office or hybrid there fits
    if GROUNDS[q].search(quote):
        return True
    # «Офис» is a reason only without a remote option: «Офис + удаленная» is a choice, the candidate picks remote.
    return q == "location" and bool(_OFFICE.search(quote)) and not _REMOTE.search(quote)


def _validated(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise InvalidAnswer(f"not JSON: {e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str):
        raise InvalidAnswer("no summary")
    for q in QUESTIONS:
        item = data.get(q)
        if not (isinstance(item, dict) and item.get("answer") in VALUES and isinstance(item.get("quote"), str)):
            raise InvalidAnswer(f"bad answer to {q}")
    return data


_ELLIPSIS = re.compile(r"…|\.{3,}")
_EDGE = " \t\n,;:!?\"'«»“”„()[]"
# Typographic quotes go, dashes and ё are unified; "#", "." and "+" stay: GROUNDS needs c#, .net, 7+.
_TYPO = str.maketrans({"«": None, "»": None, "“": None, "”": None, "„": None, '"': None,
                       "–": "-", "—": "-", "−": "-", "ё": "е", "Ё": "Е"})


def _quote_parts(quote: str) -> list[str]:
    """A quote the model shortened with «…» is checked piece by piece; one-word pieces are dropped
    (too easy to find anywhere), so are trailing punctuation and quote marks."""
    pieces = [p.strip(_EDGE).rstrip(".") for p in _ELLIPSIS.split(quote)]
    pieces = [p for p in pieces if p]
    if len(pieces) > 1:
        pieces = [p for p in pieces if len(p.split()) >= 2]
    return pieces


def _norm(s: str) -> str:
    return " ".join(s.translate(_TYPO).split()).casefold()


URL = "https://api.groq.com/openai/v1/chat/completions"
MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b")  # main, fallback
MAX_WAIT = 60  # seconds: a longer retry-after means the daily limit is spent
MAX_TEXT = 4000  # chars of vacancy text sent to the model (~1.2K tokens)
TPM = 7000  # Groq free plan: 8K tokens per minute for gpt-oss-120b; calls are paced under it with a margin

PROMPTS = {
    "is_vacancy": "Это одна или несколько конкретных вакансий работодателя (а не реклама, курс, подборка "
                  "ссылок, резюме или новости)?",
    "stack": "Основной фронтенд-фреймворк вакансии — один из: {frameworks}? Ответ no — только если в тексте прямо "
             "назван другой основной фреймворк (React, Vue, Svelte, Qt и т. п.) без {frameworks}; или это не "
             "фронтенд-разработка (чистый бэкенд, QA, мобильная, DevOps, данные); или в вакансии есть бэкенд-часть "
             "(фулстек: «Angular + C#», «backend — Java») на языке не из: {backend} (Java, .NET/C#, Python, PHP, "
             "Go и т. п.) — тогда no, даже если фронтенд на {frameworks}. Если {frameworks} назван среди вариантов "
             "(«React, Vue или Angular») — yes. Если это фронтенд без названного фреймворка (просто «JavaScript», "
             "«TypeScript», «Frontend») и другой фреймворк тоже не назван — yes. Фулстек/AI-разработчик без "
             "названного языка бэкенда — unknown. "
             "Прочие технологии сверх стека кандидата на ответ не влияют.",
    "level": "Уровень подходит кандидату (опыт ~3,5 года, Middle или Senior)? Ответ no — только если вакансия явно "
             "для Junior/стажёра или для Lead/архитектора/руководителя, или минимальный требуемый опыт больше 5 лет "
             "(«от 6 лет», «7+ лет»). Подходят — это не no: «от 1 года», «1–3 года», «3–6 лет», «от 5 лет», "
             "«не менее 5 лет». Если уровень и опыт не указаны — yes.",
    "location": "Можно работать удалённо из Беларуси или в офисе/гибриде в Минске? Ответ no — только если в тексте "
                "есть слова о формате работы, исключающие кандидата: «офис»/«on-site»/«гибрид» не в Минске без "
                "варианта удалёнки; удалёнка только из определённых стран (РФ, ЕС, Великобритания, США и т. п.); "
                "переезд, резидентство или гражданство. Один город («Location: Москва», «Компания, Москва») — это "
                "адрес компании, а не формат работы: по нему no не ставь, ответ unknown. Если можно на выбор офис "
                "или удалённо («Офис + удаленная») — yes. Удалёнка без ограничения по стране — yes.",
    "spoken_english": "Требуется разговорный английский (созвоны, общение с заказчиком, собеседование "
                      "на английском)? yes — если об этом сказано прямо, или требуется B2 и выше, или команда "
                      "международная/англоязычная. Если указан только уровень ниже B2 (A2, B1, B1+, Pre-Intermediate, "
                      "Intermediate) без слов о созвонах и общении — unknown. Если нужно только читать/писать "
                      "по-английски или английский не упоминается — ответ no.",
}
INSTRUCTIONS = """Ты отбираешь вакансии для кандидата. Профиль кандидата:

{profile}

Ответь на вопросы о вакансии: yes, no или unknown. unknown — только если в тексте вакансии правда нет ответа;
не угадывай, но и не прячь в unknown то, что в тексте сказано. Название вакансии (первая строка) — тоже текст.
Ответы и summary не должны противоречить: если по summary вакансия не подходит, ответ на вопрос о причине — no
с цитатой.
К каждому ответу дай quote — точную дословную цитату из текста вакансии (несколько слов), на которой основан ответ;
если цитаты нет — пустая строка. summary — одно предложение по-русски: чем вакансия интересна или почему нет.

Вопросы:
{questions}"""


class ScorerUnavailable(Exception):
    """No model could assess the vacancy right now: keep it pending."""


class _ModelFailed(Exception):
    """One model failed; the message is safe to log (no key, no request body)."""


def schema() -> dict:
    answer = {
        "type": "object",
        "properties": {"answer": {"type": "string", "enum": list(VALUES)}, "quote": {"type": "string"}},
        "required": ["answer", "quote"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {**{q: answer for q in QUESTIONS}, "summary": {"type": "string"}},
        "required": [*QUESTIONS, "summary"],
        "additionalProperties": False,
    }


def vacancy_text(v) -> str:
    head = [v.title, v.company or "", v.location or ""]
    return "\n".join(line for line in head if line) + "\n\n" + v.text


class GroqScorer:
    def __init__(self, api_key: str, profile: Profile, http, sleep):
        self.api_key = api_key
        self.http = http
        self.sleep = sleep
        self.exhausted: set[str] = set()
        self.wait = 0.0  # seconds to wait before the next call, so the per-minute token limit holds
        stack = {"frameworks": ", ".join(profile.frameworks), "backend": ", ".join(profile.backend) or "—"}
        questions = "\n".join(f"- {q}: {PROMPTS[q].format(**stack)}" for q in QUESTIONS)
        self.system = INSTRUCTIONS.format(profile=profile.text, questions=questions)

    def score(self, vacancy) -> Assessment:
        """Assess with the main model, then the fallback one. Raises ScorerUnavailable if both fail."""
        text = vacancy_text(vacancy)
        problems = []
        for model in MODELS:
            if model in self.exhausted:
                continue
            if self.wait:
                self.sleep(self.wait)
                self.wait = 0.0
            try:
                assessment = self._ask(model, text)
            except _ModelFailed as e:
                problems.append(f"{model.split('/')[-1]}: {e}")
                continue
            assessment.fallback_why = "; ".join(problems) or None
            return assessment
        raise ScorerUnavailable("; ".join(problems))

    def _ask(self, model: str, text: str) -> Assessment:
        response = self._post(model, text)
        if response.status_code == 429:
            wait = _retry_after(response)
            if wait > MAX_WAIT:
                self.exhausted.add(model)  # daily limit: skip it for the rest of the run
                raise _ModelFailed(f"HTTP 429, retry after {wait:.0f}s")
            self.sleep(wait)  # per-minute limit: wait it out once
            response = self._post(model, text)
        if response.status_code != 200:
            raise _ModelFailed(f"HTTP {response.status_code}")
        self.wait = 60 * _tokens(response) / TPM
        try:
            return parse_assessment(response.json()["choices"][0]["message"]["content"], text, model)
        except (InvalidAnswer, ValueError, KeyError, IndexError, TypeError) as e:
            raise _ModelFailed(f"bad reply ({type(e).__name__})") from None

    def _post(self, model: str, text: str):
        try:
            return self.http.post(URL, headers={"Authorization": f"Bearer {self.api_key}"},
                                  json=self._body(model, text), timeout=60)
        except requests.RequestException as e:
            raise _ModelFailed(type(e).__name__) from None  # the message may echo request details

    def _body(self, model: str, text: str) -> dict:
        return {
            "model": model,
            "messages": [{"role": "system", "content": self.system}, {"role": "user", "content": text[:MAX_TEXT]}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "assessment", "strict": True, "schema": schema()}},
            "reasoning_effort": "low",
            "max_completion_tokens": 1500,
        }


def _tokens(response) -> int:
    try:
        return int(response.json()["usage"]["total_tokens"])
    except Exception:
        return 0


def _retry_after(response) -> float:
    try:
        return float(response.headers.get("retry-after", MAX_WAIT + 1))
    except ValueError:
        return MAX_WAIT + 1
