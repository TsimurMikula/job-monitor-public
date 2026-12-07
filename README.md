# Бот вакансий

[![tests](https://github.com/TsimurMikula/job-monitor-public/actions/workflows/tests.yml/badge.svg)](https://github.com/TsimurMikula/job-monitor-public/actions/workflows/tests.yml)

Бот сам находит подходящие вакансии и присылает их в Telegram с причинами. Площадки вручную листать не нужно.

![Сообщение бота в Telegram](docs/bot-message.png)

## Что он делает

Несколько раз в день бот читает Хабр Карьеру и 20+ публичных Telegram-каналов, отсеивает явно чужое простыми
правилами, остальное оценивает нейросетью по профилю кандидата. Треков два: Angular и AI
(разработка с ИИ-агентами, ИИ-сервисы). У каждого свой профиль и свои правила; если вакансия может подойти
обоим, она оценивается дважды. Бот присылает:

- «✅ Подходит» — сразу: трек, оценка одной фразой, проверки по пунктам (с цитатами, если модель их привела), ссылка;
- «🤔 Возможно» — одной сводкой вечером;
- напоминание, если на отклик долго не отвечают, и пометку «уже откликался» на повторной вакансии.

Бот работает в GitHub Actions. Днём раз в час его вызывает Cloudflare Worker, а cron GitHub — запасной: он пропускает
или задерживает большую часть срабатываний. Пора ли начинать, бот решает сам. LLM — бесплатный тариф Groq, своего
сервера нет.

```mermaid
flowchart LR
    S["Хабр Карьера<br/>Telegram-каналы"] --> D["Новые<br/>и не дубли"]
    D --> P["Префильтр: какой трек<br/>роль, стек, уровень, формат"]
    P --> L["LLM (Groq)<br/>5 вопросов по профилю<br/>трека, JSON-схема"]
    L --> V["Код проверяет цитаты<br/>и выносит вердикт"]
    V -->|подходит| T["Telegram: сразу"]
    V -->|возможно| E["Telegram: сводка вечером"]
    V -->|нет| X["не отправлять"]
    ST[("ветка state")] <--> D
```

Главное решение: **модель отвечает на вопросы, а вердикт считает код.** Модель говорит «да / нет / неясно»
по пяти пунктам и приводит дословную цитату. Отказ по пункту засчитывается, только если цитата есть в тексте
вакансии и называет причину (исключение — вопрос «это вообще вакансия?»: он про весь пост). Иначе ответ
становится «неясно». Подробнее — [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Цифры

| Что | Сколько |
|---|---|
| Размеченный набор для оценки качества | 63 записи: 50 — Angular (18 должны приходить), 13 — AI (10 должны приходить) |
| Полнота Angular (подходящие не теряются) | **69% → 100%** (11 из 16 → 18 из 18) |
| Полнота AI | 10 из 10 |
| Лишние по отчёту | Angular — 1 из 32 неподходящих, AI — 0 из 3 |
| Тесты pytest | больше 300 |
| Источники | Хабр Карьера и 20+ Telegram-каналов |

Честно о метрике: 69% — первый промпт Angular, когда успели оценить 40 вакансий из 50. 100% в обоих треках
получены на тех же вакансиях, по которым правились промпт и код, так что это не оценка на новых данных.
AI-набор маленький, а 3 его неподходящие вакансии взяты из набора Angular, поэтому разных вакансий 60.
Между прогонами модели часть вердиктов меняется. Раунды лежат в `eval/results-*.json`, отчёт строится без вызова
модели: `python -m jobbot.eval report`.

Отчёт берёт сохранённые вердикты, а код с тех пор менялся. Если разобрать те же ответы нынешним кодом, полнота
не меняется, а лишних у Angular становится 2 из 32. У AI в первых двух прогонах было 2 лишние из 3. Код поправили
по этим двум ошибкам, и в третьем прогоне с моделью лишних нет.

## Как я работал с Claude Code

Бота я сделал с Claude Code. Подробно — как задача доходит до агента, чем я его проверяю, какие были ошибки и что
из них стало правилами: [docs/how-i-work-with-ai.md](docs/how-i-work-with-ai.md). Коротко:

- **Сначала проверка, потом код.** Новое поведение начиналось с теста (TDD), качество оценки — с размеченного
  набора. Спорные вакансии набора Angular я размечал сам: что считать подходящим, решает не модель.
- **Скиллы** ([.claude/skills](.claude/skills)): поиск вакансий в моём браузере (только чтение), пакет отклика
  на одну вакансию и пакетный отклик. Отправку подтверждаю я.
- **Большие задачи по этапам:** сессия-оркестратор пишет план, каждый этап идёт отдельной сессией, результат
  проверяется по файлам, а не по отчёту.
- **Проверка фактов кодом:** резюме под вакансию сверяется с мастер-резюме (`jobbot.apply check`). Факт, цифра
  или технология не из мастера — ошибка, поэтому агент не может приписать лишнего.

Два сбоя и как их поймали:

1. **Модель выдумывала цитаты** в обоснование отказа. Теперь код ищет каждую цитату в тексте вакансии:
   не нашёл — отказ превращается в «возможно».
2. **Страховка в коде оказалась слишком строгой:** «свободный русский» она посчитала требованием разговорного
   английского и отсеяла подходящую вакансию. Это показал прогон по размеченному набору, правило исправили.

## Тесты

Нужен Python 3.12+. Ключи и доступ к площадкам для тестов не нужны:

```bash
pip install -e ".[dev]"
python -m pytest
```

Бот ходит на сайты редко и с паузами, при отказе отступает ([docs/fetch-policy.md](docs/fetch-policy.md)).

## Об этой копии

Это публичная копия рабочего репозитория: он закрыт, потому что в нём мои отклики. Копию обновляет скрипт по
белому списку файлов. Профили, резюме и ответы форм здесь — примеры, расписание запуска выключено. В сохранённых
страницах для тестов контакты и подписи авторов заменены заглушками. В наборе `eval/` у всех вакансий одинаково
скрыты компании, номера, ссылки и пояснения модели, а метки, вердикты и ответы на вопросы прежние. Права
на тексты вакансий остаются у их авторов; лицензия MIT относится к коду.

Автор — Timur Mikula, [github.com/TsimurMikula](https://github.com/TsimurMikula).

## In English

A job-search bot in Python. It runs in GitHub Actions: a Cloudflare Worker calls it every hour during the day,
GitHub cron is the backup, and the bot decides whether it is time to work. It collects vacancies from Habr Career
and 20+ public Telegram channels, drops clear misses with rules, asks an LLM (Groq) five yes / no / unknown questions with a
strict JSON schema, and sends the good ones to Telegram. There are two tracks, Angular and AI (building with AI
agents, AI services), each with its own candidate profile and rules; a vacancy that may fit both is scored twice.
The code, not the model, makes the verdict, and it checks quotes against the vacancy text: a rejection without
a real quote does not count (except for "is this a vacancy at all?", which is about the whole post).

The eval set has 63 labeled entries (60 different vacancies). Angular: 50 entries; recall went from 69% (11 of 16,
with 40 of the 50 scored) to 100% (18 of 18), with 1 of 32 unsuitable vacancies let through. AI: 13 entries, recall
10 of 10, with none of the 3 unsuitable ones let through. Both were measured on the same vacancies that were used for
tuning, so this is not a result on new data, and the AI set is small. Some verdicts change between model runs.
These are saved verdicts, and the code has changed since: re-parsing the same answers with the current code keeps
recall and lets through 2 of 32 for Angular. The first two AI runs let through 2 of 3; the code was then fixed for
exactly those two errors, and the third run with the model let none through.

In the public copy of the eval set, companies, vacancy numbers, links and the model's summaries are hidden for every
vacancy in the same way; labels, verdicts and answers are unchanged.

There are more than 300 pytest tests. Built with Claude Code and checked with tests, evals and real runs.
How the work with the agent is organized (in Russian): [docs/how-i-work-with-ai.md](docs/how-i-work-with-ai.md).
