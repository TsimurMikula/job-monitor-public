# Образцы: отклики на AI-вакансии (вайбкодер, Product Builder, AI-разработчик)

Правила — `docs/apply-style.md` (лимиты каналов, штампы, концовка, приветствие). Здесь — что меняется для AI-трека.
Резюме — вариант `ai` (`"variant": "ai"` в `cv-*.json`, образца в копии нет).
Готовые ответы для формы: `config/apply/answers.yaml` → `ai_experience` («3–5 предложений о том, что делали
с нейросетями»), `ai_tools`, `github_project` (пока пусто: репозиторий не опубликован, ссылку не ставить).

## Что меняется по сравнению с Angular-откликами
- **Главное — кейс, а не стаж.** Такие вакансии просят «покажи, что сделал с агентами», «процесс → что сделал
  лично ты → результат в цифрах». Поэтому `{my_fact}` чаще берём из проекта `bot`, а 3,5 года на Angular —
  второй фразой, как доказательство, что код агента читаешь и правишь сам.
- **Кто писал код — честно:** «код писал Claude Code, я ставил задачи, выбирал решения и проверял».
  В этих ролях это плюс, а не оправдание.
- **Пробелы одной фразой, без извинений:** Python — «по своему проекту, коммерческого пока нет».
- Если вакансия просит ссылку на GitHub или «работающую штуку» — это первое, что выполняем (правило Telegram).
  Пока `github_project` пуст, пишем «код покажу на созвоне или пришлю архивом» и предупреждаем пользователя.

## Какой факт мастера брать под требование вакансии
| В вакансии | `{my_fact}` из |
|---|---|
| Claude Code / Cursor, правила, скиллы, хуки, «харнес» | `p1.f11`, `p1.f5`, `bot.f6` |
| параллельные агенты, worktree, оркестрация, субагенты | `bot.f8`, `p1.f6` |
| LLM по API, интеграции, structured output, tool use | `bot.f2` |
| eval, качество ответов модели, «как ловишь ошибки агента» | `bot.f3`, `bot.f7`, `bot.f1` |
| автоматизация, сбор данных, расписание, CI | `bot.f4`, `bot.f5` |
| «от идеи до результата», Product Builder, работа с фаундером | `bot.f1`, `p1.f10` |
| большой чужой код, рефакторинг, архитектура | `p1.f3`, `p1.f8` |
| «один сбой и как устранили» | `bot.f2` (модель выдумывала цитаты — их сверяет код), `bot.f3` |

Плейсхолдеры: `{company}`, `{role}`, `{vacancy_detail}` — одна деталь из вакансии; `{my_fact}` — факт мастера
своими словами; `{format}` — город и формат по `docs/apply-style.md` (правило 12). Образцы различаются по
структуре: не используй один и тот же два раза подряд.

## Telegram · RU (≤ 500 символов)

### 1. Деталь → как я работаю → стаж
```text
Здравствуйте! Пишу по вакансии {role} в {company}.

В описании у вас {vacancy_detail}. Я как раз так работаю: {my_fact}. Ещё у меня 3,5 года коммерческой разработки на Angular и TypeScript.

Живу в Минске. Резюме ниже. Если по опыту подхожу, буду рад сделать тестовое.
```

### 2. Вакансия просит показать, что сделано с агентами
```text
Здравствуйте! По вакансии {role}: вы просите показать работу с агентами. Мой пример — бот, который сам ищет мне вакансии. Код писал Claude Code, я ставил задачи и проверял тестами и eval, полнота оценки выросла с 69% до 100%.

Резюме прикрепил. Если интересно, расскажу, как устроены проверки.
```

### 3. Python как основной язык
```text
Здравствуйте! Откликаюсь на {role} в {company}.

Вижу в вакансии: {vacancy_detail}. Python у меня по своему проекту: бот в GitHub Actions с LLM по API и тестами pytest. Коммерческий опыт — 3,5 года на TypeScript, {my_fact}.

Тестовое на Python сделаю. Я в Минске, резюме ниже.
```

## Telegram · EN

### 1. Detail → how I work
```text
Hi! I'm writing about the {role} role at {company}.

You mention {vacancy_detail}. That is how I work: {my_fact}. I also have 3.5 years of commercial Angular and TypeScript work.

I'm in Minsk (UTC+3). CV is in the file below. Happy to do a test task if my experience fits.
```

### 2. Case first
```text
Hi, re: {role} at {company}. My best example of work with agents is a bot that finds jobs for me. Claude Code wrote the code; I set the tasks and checked it with tests and evals. Scoring recall went from 69% to 100%.

CV below. I can walk you through how the checks work.
```

## Email · RU (≤ 1200 символов)
Тема: «{role}: Иван Петров, разработка с AI-агентами»

```text
Здравствуйте!

В вакансии {role} вы пишете про {vacancy_detail}. Я так и работаю: {my_fact}.

Пример — мой бот вакансий на Python. Код писал Claude Code, а я ставил задачи, выбирал решения и проверял результат тестами и eval. LLM по API оценивает вакансии по строгой JSON-схеме, и на 50 размеченных вакансиях полнота оценки выросла с 69% до 100%. До этого 3,5 года делал американский продукт на Angular и TypeScript, так что код агента читаю и правлю сам.

{company_interest} {format}. Если по опыту подхожу, буду рад сделать тестовое.

Иван Петров
{phone} · {email}
Резюме во вложении.
```
`{company_interest}` — одна фраза о продукте компании по правилу 7 `docs/apply-style.md` (или убрать).

## Email · EN
Subject: "{role}: Ivan Petrov, building with AI agents"

```text
Hi,

Your {role} post mentions {vacancy_detail}. That is how I work: {my_fact}.

One example is my job-search bot in Python. Claude Code wrote the code; I set the tasks, made the design calls and checked the result with tests and evals. An LLM scores vacancies via API with a strict JSON schema, and on 50 labeled vacancies recall went from 69% to 100%. Before that I spent 3.5 years on a US product in Angular and TypeScript, so I read and fix the agent's code myself.

I'm in Minsk (UTC+3), open to remote work. Happy to do a test task if my experience fits.

Ivan Petrov
{phone} · {email}
CV attached.
```

## Форма · RU (≤ 800 символов)

### 1. Хабр Карьера / hh.ru
```text
Здравствуйте! Откликаюсь на {role}. В вакансии {vacancy_detail}, у меня похожий опыт: {my_fact}. Пример работы с агентами — мой бот вакансий: Python, LLM по API, eval на 50 вакансиях, тесты. Код в нём писал Claude Code, а я ставил задачи и проверял. До этого 3,5 года коммерческой разработки на Angular и TypeScript.
```

### 2. Вопрос формы про опыт с нейросетями
Первая фраза — ответ на вопрос: `ai_experience` из `config/apply/answers.yaml`, дословно или короче.

## Форма · EN
```text
Hi, applying for {role}. Your post mentions {vacancy_detail}, and I have done close to that: {my_fact}. My main example of work with agents is a job-search bot: Python, an LLM via API, an eval on 50 vacancies, tests. Claude Code wrote the code; I set the tasks and checked the result. Before that, 3.5 years of commercial Angular and TypeScript.
```
