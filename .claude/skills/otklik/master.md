# Мастер-резюме

Собираешь или дополняешь факты о кандидате. Всё, что потом попадёт в резюме, должно быть здесь:
`check` отклоняет факт, цифру или технологию, которых нет в мастере.

## Файлы
- `config/apply/master.yaml` — в git. Формат — как в `tests/fixtures/apply/master.yaml`:
  `name`, `file_stem` (`Petrov_Ivan_Frontend_Angular_CV`), `headline`, `location`, `links`,
  `skills` (список групп в порядке резюме: `group: {ru, en}`, `skills: {имя: [синонимы]}`), `learning`, `languages`, `projects` (`id`, `company`, `role`, `start`/`end`
  как `"2022-04"`, `end: null` — по н. в., `about`, `stack`, `facts`), `previous` (работа не в разработке:
  одной строкой, в стаж не входит), `education`. Все тексты — `{ru: …, en: …}`.
  Факт: `id` = `<проект>.f<n>`, одно законченное достижение с результатом и цифрой, если она есть.
  **Варианты резюме** (AI-трек, с 28.11.2026): `own_projects` — личные проекты (как `projects`, плюс `link`;
  в стаж не входят); `variants.<имя>` — `file_stem`, `headline`, `header_stack`, `sections` (порядок разделов:
  `summary`, `own_projects`, `experience`, `skills`, `previous`, `education`, `languages`), `skill_groups`
  (`id` групп по порядку). Группа или факт с `only: [ai]` — только в этом варианте. Основное Angular-резюме
  (без `variant`) видит только группы и факты без `only` и не видит `own_projects`: дописывай AI-факты так,
  чтобы оно не изменилось.
- `config/apply/answers.yaml` — в git: ответы для форм (`salary`, `notice_period`, `english`, `citizenship`,
  `relocation`, `work_format`, `github`, `personal_data_consent` и любые новые поля), RU и EN.
- `config/apply/contacts.local.yaml` — только на компьютере: `phone`, `email`, `telegram`, `linkedin`.
- `config/apply/photo.local.jpg` — только на компьютере: квадрат ~400×400, до 200 КБ.
  Посоветуй держать копию контактов и фото в облаке: в git их нет.

## Сбор
1. Пользователь вставляет текст профиля hh или LinkedIn. Разбери его в проекты и черновые факты.
2. Интервью по каждому проекту, по 2–4 вопроса за раз: что именно делал сам, какой результат,
   какие цифры (время, проценты, пользователи, размер команды, сколько экранов/модулей), какой стек.
   Цифру, которую пользователь не помнит, не придумывай: факт без цифры.
3. Сверь стек с шапкой `config/profile.md` (`frameworks`, `backend`, `skills`, `learning`): расхождение —
   спроси, что верно, и поправь оба файла. Навыки с `only: [ai]` сверяй с `config/ai-profile.md`.
4. Английские тексты фактов пиши сам, затем покажи пользователю RU и EN рядом на вычитку.
   Имя латиницей — Ivan Petrov.
5. Готово, когда у каждого проекта есть даты, должность, стек и ≥ 3 факта, а пользователь подтвердил вычитку.
