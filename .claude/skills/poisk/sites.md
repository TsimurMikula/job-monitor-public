# Площадки скилла «поиск»

Свежесть берётся из `python -m jobbot.search since` (`hours`, `days`, `linkedin_f_TPR`).
`period` для hh и getmatch — ближайшее значение не меньше `days`: 1, 3 или 7.
Порядок площадок: Хабр → rabota.by → hh.ru → getmatch → LinkedIn (самая строгая — последней).
У каждого запроса — трек карточек, которые он находит: **[A]** Angular, **[AI]** AI-трек, **[оба]**.
Кириллицу, кавычки и пробелы (`+`) в адресе Chrome кодирует сам — адрес можно открывать как написан.

Карточка для `check`/`remember`: `{"url", "company", "title", "site", "date", "place"}` — ссылка без
хвоста трекинга (`?…` у hh, LinkedIn, Хабра можно отрезать: id стоит в пути).

## Хабр Карьера (без входа)
Фронтенда и фулстека на Хабре мало (26.10 — 24 вакансии всего), поэтому один список без фильтров уровня:
- [оба] `https://career.habr.com/vacancies?s[]=3&s[]=4&type=all&sort=date` — фронтенд (`s[]=3`) + фулстек (`s[]=4`), новые сверху.
- [A] `https://career.habr.com/vacancies?q=Angular&type=all&sort=date` — Angular в любой специализации.
- [AI] `https://career.habr.com/vacancies?q=%22Claude+Code%22+OR+вайбкодер+OR+вайбкодинг+OR+LLM&type=all&sort=date`
  — `q=` ищет по всему тексту и шумит (28.11 за месяц — единицы AI-ролей); хватает первой страницы.

Фильтр уровня `qid[]` с двумя значениями отдаёт ошибку 500 — не ставить; уровень видно в карточке.
25 карточек на странице, следующая — `&page=2`; листать, пока дата карточки не старше `since`.
Карточки одним вызовом (javascript_tool, только чтение):
```js
[...document.querySelectorAll('.vacancy-card')].map(c=>{const a=c.querySelector('.vacancy-card__title a');
 return [c.querySelector('.vacancy-card__date time')?.getAttribute('datetime')?.slice(0,10), a?.href.split('?')[0],
  a?.innerText.trim(), c.querySelector('.vacancy-card__company')?.innerText.trim(),
  c.querySelector('.vacancy-card__meta')?.innerText.replace(/\s+/g,' ')].join(' | ')})
```
Описание — на странице `/vacancies/<id>` (get_page_text). Большую часть Хабра бот уже видел — `check` их отсеет.

## rabota.by (Беларусь, без входа или со входом)
Одна база с hh.ru: ссылка `rabota.by/vacancy/<id>` = `hh.ru/vacancy/<id>`.
- [A] По названию: `https://rabota.by/search/vacancy?text=NAME%3A%28Angular+OR+Frontend+OR+Front-end+OR+%D0%A4%D1%80%D0%BE%D0%BD%D1%82%D0%B5%D0%BD%D0%B4+OR+NestJS+OR+Fullstack+OR+Full-stack+OR+%D0%A4%D1%83%D0%BB%D1%81%D1%82%D0%B5%D0%BA+OR+TypeScript%29&area=16&order_by=publication_time&search_period=<period>`
  (`NAME:(Angular OR Frontend OR Front-end OR Фронтенд OR NestJS OR Fullstack OR Full-stack OR Фулстек OR TypeScript)`).
- [A] По тексту: `https://rabota.by/search/vacancy?text=Angular&area=16&order_by=publication_time&search_period=<period>`
  (ловит «Frontend Developer» с Angular в описании; много чужих — .NET/Java с Angular в стеке).
- [AI] По названию: `https://rabota.by/search/vacancy?text=<AI_NAME> NOT NAME:(торговый OR выкладке OR страховой OR коммерческий)&area=16&order_by=publication_time&search_period=<period>`,
  `<AI_NAME>` — ниже (28.11: 37 за 30 дней по всей РБ; 29.11 за неделю — 41, из них 30 «торговый агент»: hh ищет
  «AI agent» как «агент»). `NOT NAME:(…)` убирает большую часть таких карточек (02.12 за неделю — 16, Product Builder
  на месте), остальные — отсев по названию. `professional_role=96` здесь не ставить: теряет Product Builder.
- [AI] По тексту: `https://rabota.by/search/vacancy?text=<AI_TEXT>&area=16&professional_role=96&order_by=publication_time&search_period=<period>`
  (`professional_role=96` — «Программист, разработчик»; половина — чужой стек с Cursor «плюсом», отсев по названию).

Запросы AI-трека (новое частое название — дописать сюда):
- `<AI_NAME>` = `NAME:(вайбкодер OR вайбкодинг OR "вайб-кодер" OR вейбкодер OR "vibe coder" OR "vibe coding" OR "product builder" OR "product engineer" OR "AI-разработчик" OR "AI разработчик" OR "ИИ-разработчик" OR "AI developer" OR "AI-программист" OR "AI engineer" OR "AI-инженер" OR "ИИ-инженер" OR LLM OR "AI automation" OR "AI-автоматизации" OR "AI-автоматизатор" OR "AI-интегратор" OR "ИИ-агентов" OR "AI-агентов" OR "AI agents" OR "AI agent" OR agentic OR "AI-first" OR "AI-native" OR "AI fullstack" OR "Claude Code")`
- `<AI_TEXT>` = `"Claude Code" OR Cursor OR вайбкодинг OR "vibe coding" OR "AI-assisted" OR Codex OR Windsurf`
  (на hh.ru — `"Claude Code" OR вайбкодинг OR "vibe coding" OR вайбкодер`: Cursor и Codex там тонут в чужом стеке).

`area=16` — вся Беларусь, `area=1002` — только Минск, `work_format=REMOTE` — только удалёнка.
20 карточек на странице, следующая — `&page=1`. **Ловушка:** при пустой выдаче заголовок «По запросу … ничего
не найдено», а ниже 20 «похожих» вакансий — их не брать. Число — в заголовке «Найдено N вакансий».
Карточки одним вызовом (то же на hh.ru):
```js
({h:document.querySelector('[data-qa="title"], h1')?.innerText,
  cards:[...document.querySelectorAll('[data-qa="vacancy-serp__vacancy"]')].map(c=>[
   c.querySelector('a[href*="/vacancy/"]')?.href.split('?')[0], c.querySelector('[data-qa="serp-item__title-text"]')?.innerText,
   c.querySelector('[data-qa="vacancy-serp__vacancy-employer"]')?.innerText.replace(/\s+/g,' '),
   c.querySelector('[data-qa="vacancy-serp__vacancy-address"]')?.innerText, /удал[её]нно/i.test(c.innerText)?'remote':'',
   (c.innerText.match(/Опыт[^\n]*/)||[''])[0]].join(' | '))})
```
Ссылки бывают и на hh.ru, и на rabota.by — это одна вакансия. Описание — страница вакансии, get_page_text
(вверху: зарплата, опыт, «Оформление», «Формат работы»; внизу «Ключевые навыки», уровень английского).
Вход на rabota.by/hh.ru для поиска не нужен.

## hh.ru (удалёнка в компаниях РФ)
- [A] `https://hh.ru/search/vacancy?text=Angular&work_format=REMOTE&order_by=publication_time&search_period=<period>`
- [A] `https://hh.ru/search/vacancy?text=NestJS&work_format=REMOTE&order_by=publication_time&search_period=<period>`
- [AI] `https://hh.ru/search/vacancy?text=<AI_NAME>&work_format=REMOTE&professional_role=96&items_on_page=100&order_by=publication_time&search_period=<period>`
  (28.11: 113 за 30 дней — самый большой источник AI-трека; ≈ 25 за неделю). Только здесь допиши внутрь скобок
  `<AI_NAME>`: `OR "ИИ-ассистентами" OR "ИИ-автоматизация" OR "автоматизации AI"` (отдельно проверено 02.12:
  за 7 дней 3 вакансии, все по теме, раньше терялись из-за названия).
- [AI] `https://hh.ru/search/vacancy?text=<AI_TEXT>&work_format=REMOTE&professional_role=96&items_on_page=100&order_by=publication_time&search_period=<period>`
  с hh-вариантом `<AI_TEXT>`. `items_on_page=100`: карточки догружаются прокруткой окна (по ~1000 px, до конца).
  `<AI_NAME>` и `<AI_TEXT>` — в разделе rabota.by. Прежний `NAME:((AI OR LLM OR ИИ) AND (Frontend OR …))` входит в `<AI_NAME>`.

Без `area` — все регионы (26.10: Angular, удалёнка, 7 дней — 21 вакансия, из них 2 ✅ и 2 🤔 — самая
полезная площадка пробного запуска). Та же ловушка с «ничего не найдено».
Главный риск — работа из Беларуси: «гражданство/резидентство РФ», «только РФ» → ❌; только «Оформление по ТК РФ»,
госзаказчик/ОПК → 🤔 (уточнить у работодателя); «ИП / самозанятый / ГПХ» как вариант — не причина отказа.

## getmatch.ru (без входа)
Текстового поиска нет, только фильтры:
- [оба] `https://getmatch.ru/vacancies?p=1&sa=any&pa=<period>d&sp=js_frontend&sp=fullstack&se=middle&se=senior`
  (AI-трек отдельного фильтра не имеет: AI-роль видно по названию или тексту).

`sp=js_frontend` — «JavaScript / TypeScript», `sp=fullstack`, `se=` — уровни, `pa=1d|3d|7d` — период,
`l=remote` — только удалёнка (не ставить: офис в Минске тоже подходит, а отсев по месту — по карточке).
Вакансий мало (26.10: фронтенд за неделю — 5). Карточка показывает города, формат, стек, уровень английского
(«Английский: B2» → почти всегда ❌). Ссылка — `getmatch.ru/vacancies/<id>-<slug>`; описание — на ней.

## LinkedIn (со входом пользователя)
`https://www.linkedin.com/jobs/search/?keywords=<запрос>&geoId=<гео>&f_TPR=<linkedin_f_TPR>&sortBy=DD[&f_WT=2]`
| Трек | Запрос (`keywords`) | `geoId` | `f_WT` |
|---|---|---|---|
| A | `Angular` | `101705918` (Беларусь) | — (офис/гибрид в Минске тоже) |
| A | `Angular` | `91000000` (Евросоюз) | `2` (удалёнка) |
| A | `NestJS` | `91000000` | `2` |
| оба | `Frontend` | `101705918` | — |
| AI | `(AI OR LLM) AND (frontend OR fullstack)` | `91000000` | `2` |
| AI | `AI OR LLM OR "Claude Code" OR "vibe coding"` | `101705918` | — |

Для AI-трека LinkedIn почти пуст (28.11 за месяц: Беларусь — 3 мимо, ЕС — только «жить в стране»): эти два
поиска — первая страница, без второй.

`f_TPR=r86400` — сутки, `r604800` — неделя (не больше). `sortBy=DD` — новые сверху. `f_WT=2` — удалёнка
(`1` офис, `3` гибрид). LinkedIn перенаправляет на `/jobs/search-results/…` и сам подставляет фильтры
(«Последняя неделя», «Удаленная работа» — зелёные кнопки); интерфейс на русском. Число — «99 результатов» вверху.
При малой выдаче ниже идёт блок «Мы нашли больше результатов, связанных с…» — эти карточки не брать
(26.10: Angular/Беларусь — 2 результата, оба нерелевантные).
**Скролл:** список слева сначала показывает 3–7 карточек; остальные подгружаются при прокрутке **самого списка**
(колонка слева), не окна. Карточки со скроллом одним вызовом (крутит список 10 раз с паузами 2–4,5 с):
```js
const list=[...document.querySelectorAll('div')].find(e=>/(auto|scroll)/.test(getComputedStyle(e).overflowY)
  && e.scrollHeight>e.clientHeight+50 && e.querySelector('[componentkey^="job-card-component-ref-"]'));
const seen=new Map(); const grab=()=>{for(const e of list.querySelectorAll('[componentkey^="job-card-component-ref-"]')){
  const id=e.getAttribute('componentkey').slice(23), t=e.innerText.trim(); if(t&&(!seen.has(id)||t.length>seen.get(id).length)) seen.set(id,t);}};
for(let i=0;i<10;i++){grab(); list.scrollBy(0,350+Math.random()*200); await new Promise(r=>setTimeout(r,2000+Math.random()*2500));}
grab(); [...seen].map(([id,t])=>id+' :: '+t.split('\n').map(s=>s.trim()).filter(s=>s&&!/подтвержденная вакансия|^Выбрано/.test(s)).slice(0,5).join(' | '))
```
25 на странице, следующая — `&start=25`. Не больше 2 страниц на поиск.
Карточка: название, компания, место («Германия (Удаленная работа)», «Европейский союз (Удаленная работа)»), давность.
«Германия / Испания / Польша (Удаленная работа)» — почти всегда жить в этой стране и знать её язык.
Описание: открыть `https://www.linkedin.com/jobs/view/<id>/` (навигация, без кликов по карточкам), текст — между
«Об этой вакансии» и «Отправлять оповещения»:
```js
const t=document.querySelector('main').innerText, a=t.indexOf('Об этой вакансии'); t.slice(a, t.indexOf('Отправлять оповещения', a))
```
Ответ инструмента обрезается на ~1–2 тыс. символов: длинный текст брать кусками (`slice`) или get_page_text.
Ссылка в шортлист — `https://www.linkedin.com/jobs/view/<id>/`.
«Easy Apply», «Apply», «Save», «Message» — **не нажимать**.
Самый частый отказ: «European Union (Remote)» + «must be based in / authorized to work in EU» → ❌ по месту.

## Не смотрим (проверено)
- **hirify.me** — условия сервиса (п. 3.1) разрешают ИИ-агентам только официальный доступ (Hirify Plus,
  `hirify.me/mcp-api`), не через интерфейс. Пользователь получает hirify через свой фильтр с уведомлениями в Telegram.
- **jobs.devby.io** — 26.10 на всём сайте 6 вакансий, ни одной фронтенд/фулстек.
- **Djinni, Himalayas, доски удалёнки** — пусто для профиля.
