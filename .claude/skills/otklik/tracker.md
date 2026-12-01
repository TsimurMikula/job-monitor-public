# Учёт откликов

`config/applications.yaml` — список отправленных откликов; формат записи — в комментарии в начале файла.
Бот читает его в каждом запуске: напоминает, если `status: sent` и наступил `followup_at` (не больше 2 раз
на отклик, `mute: true` — никогда), и помечает вакансию «🔁 Уже откликался», если её `keys` совпали.
Компанию из команды пользователя ищи по полю `company` без учёта регистра; несколько совпадений — спроси, какую.

## «Отправил»
1. Спроси, правил ли пользователь текст перед отправкой. Правил → попроси вставить итог и запиши в
   `<folder>/sent.md`; нет → скопируй в `sent.md` отправленный раздел `letters.md`.
2. Добавь запись в `applications.yaml`: `id` = имя папки, `date` = сегодня, `company`/`title`/`url`/`keys`
   из `vacancy.json`, `channel` = способ отклика, `status: sent`, `track` = `angular` или `ai`, `resume` = что
   прикрепили: `hh: <название резюме на hh>`, `PDF <file_stem>` (из `cv-ru.json` → мастер или вариант) или
   `нет` (только письмо). Отправлена RU-версия — `followup_at` не пиши
   (бот поставит +6 рабочих дней); EN-версия — `followup_at` = сегодня + 9 рабочих дней (команда ниже).
3. Коммит — только с согласия пользователя:
   - `git branch --show-current` = `main`, иначе спроси;
   - `git add config/applications.yaml applications/<id>/` (PDF игнорируются `.gitignore`);
   - `git commit -m "Отклик: <компания> — <вакансия>"`, `git pull --rebase`, `git push`.

## Статусы
- «ответили <компания>» → `status: replied`; «собеседование» → `interview`; «отказ» → `rejected`;
  «закрыть» → `closed`. С этими статусами напоминаний нет.
- «тихо <компания>» → `mute: true`.
Затем коммит, как в «Отправил», шаг 3.

## «Повторное <компания>»
Повторное письмо одно на отклик. Второе напоминание бота предлагает закрыть отклик, а не писать снова.
1. Прочитай `docs/apply-style.md` (раздел про повторное письмо) и `docs/apply-examples/followup.md`.
2. Допиши в `letters.md` разделы `## followup · RU` и `## followup · EN`; проверь `python -m jobbot.apply check`.
3. Дай текст пользователю. После «отправил»: `followup_at` = сегодня + 6 рабочих дней (EN — 9);
   коммит, как выше.

Рабочие дни (выходные и праздники РБ):
`.venv/Scripts/python -c "from datetime import date; from jobbot.applications import add_business_days; print(add_business_days(date.today(), 6))"`
