"""Tailored CV (JSON written by Claude) + master CV + contacts -> HTML -> PDF via headless Edge.
Company names, dates and roles come from the master, never from the tailored JSON."""

import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from html import escape
from pathlib import Path
from string import Template

from jobbot.apply.master import Master, Variant, _month

MAX_PAGES = 2
TEMPLATE = Path(__file__).parent / "templates" / "cv.html"
EDGE_PATHS = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]
LABELS = {
    "ru": {"summary": "О себе", "skills": "Навыки", "learning": "Изучаю", "experience": "Опыт работы",
           "education": "Образование", "languages": "Языки", "present": "н. в.", "stack": "Стек",
           "previous": "До IT", "own_projects": "Личные проекты", "link": "Код", "site": "Сайт",
           "workflow": "Как работаю с AI-агентами"},
    "en": {"summary": "Summary", "skills": "Skills", "learning": "Learning", "experience": "Experience",
           "education": "Education", "languages": "Languages", "present": "Present", "stack": "Stack",
           "previous": "Before IT", "own_projects": "Personal projects", "link": "Code", "site": "Live",
           "workflow": "How I work with AI agents"},
}
CONTACT_ORDER = ("phone", "email", "telegram", "linkedin")  # github comes last, from contacts or the master
MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def build_html(cv: dict, master: Master, contacts: dict, photo_uri: str | None, compact: bool = False) -> str:
    lang = cv["lang"]
    label = LABELS[lang]
    variant = master.variant(cv.get("variant"))
    contact_values = {**{k: contacts.get(k) for k in CONTACT_ORDER},
                      "github": contacts.get("github") or master.links.get("github")}
    photo = f'<img class="photo" src="{escape(photo_uri)}" alt="">' if cv.get("photo", True) and photo_uri else ""

    def jobs(own: bool) -> str:
        return "".join(_project(b, master, lang, variant) for b in cv.get("projects", [])
                       if master.is_own(b["project"]) == own and variant.shows(master.project(b["project"])))

    def skills() -> str:
        # always all of the variant's groups, in its order (an important one must never end up in the middle)
        body = "".join(f"<p><b>{escape(g[lang])}:</b> {escape(', '.join(g['skills']))}</p>"
                       for g in variant.skill_groups)
        if master.learning:
            body += f"<p><b>{label['learning']}:</b> {escape(', '.join(master.learning))}</p>"
        return body

    bodies = {
        "summary": lambda: f"<p>{escape(cv['summary'])}</p>" if cv.get("summary") else "",
        "skills": skills,
        "own_projects": lambda: jobs(own=True),
        "experience": lambda: jobs(own=False),
        "workflow": lambda: _list(item[lang] for item in master.workflow) if master.workflow else "",
        "previous": lambda: _list(item[lang] for item in master.previous) if master.previous else "",
        "education": lambda: _list(e[lang] for e in master.education) if master.education else "",
        "languages": lambda: _list(item[lang] for item in master.languages) if master.languages else "",
    }
    sections = [_section(label[name], body) for name in variant.sections
                if (body := bodies[name]()) or name in ("skills", "experience")]

    return Template(TEMPLATE.read_text(encoding="utf-8")).substitute(
        lang=lang,
        density="compact" if compact else "",
        name=escape(master.name[lang]),
        headline=escape(cv.get("headline") or variant.headline[lang]),
        stack_line=(f'<div class="stack-line">{escape(" · ".join(variant.header_stack))}</div>'
                    if variant.header_stack else ""),
        location=escape(master.location[lang]),
        contacts=_contact_lines(contact_values),
        photo=photo,
        sections="\n".join(sections),
    )


def _contact_lines(values: dict) -> str:
    """Phone, email and Telegram, then the profile links on a new line: no "·" is left at the end of a line."""
    profiles = ("linkedin", "github")
    lines = [[_contact_link(k, v) for k, v in values.items() if v and (k in profiles) == second]
             for second in (False, True)]
    return "<br>".join(" · ".join(line) for line in lines if line)


def _contact_link(kind: str, value: str) -> str:
    """Explicit links: a PDF viewer guessing them from text breaks on "@handle" and wrapped lines."""
    value = value.strip()
    if kind == "phone":
        text, href = value, "tel:+" + re.sub(r"\D", "", value)
    elif kind == "email":
        text, href = value, "mailto:" + value
    else:
        if kind == "telegram":
            value = "t.me/" + value.lstrip("@").removeprefix("https://").removeprefix("t.me/")
        text = re.sub(r"^https?://(www\.)?", "", value).rstrip("/")
        href = "https://" + text
    return f'<a href="{escape(href)}">{escape(text)}</a>'


def _section(title: str, body: str) -> str:
    return f'<section><h2>{escape(title)}</h2>{body}</section>'


def _list(items) -> str:
    return "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>"


def _project(block: dict, master: Master, lang: str, variant: Variant) -> str:
    p = master.project(block["project"])
    label = LABELS[lang]
    period = f"{_period(p['start'], lang)} — {_period(p['end'], lang) if p.get('end') else label['present']}"
    about = f'<p class="about">{escape(p["about"][lang])}</p>' if p.get("about") else ""
    stack = about + (f'<p class="stack">{label["stack"]}: {escape(", ".join(p["stack"]))}</p>' if p.get("stack") else "")
    links = []
    if site := p.get("site"):  # {"url", "note"?: {"ru", "en"}}; the note says what the site is, e.g. a test version
        note = f' ({escape(site["note"][lang])})' if site.get("note") else ""
        links.append(f'{label["site"]}{note}: {_contact_link("link", site["url"])}')
    if p.get("link"):
        links.append(f'{label["link"]}: {_contact_link("link", p["link"])}')
    for page in p.get("pages", []):  # {"url", "label": {"ru", "en"}, "only"?}: e.g. how the project was made
        if variant.shows(page):
            url = re.sub(r"^https?://", "", page["url"].strip())
            links.append(f'<a href="https://{escape(url)}">{escape(page["label"][lang])}</a>')
    if links:
        stack += f'<p class="stack">{" · ".join(links)}</p>'
    bullets = _list(b["text"] for b in block.get("bullets", []))
    return (f'<div class="job"><div class="job-head"><span><b>{escape(p["role"][lang])}</b> — '
            f'{escape(p["company"][lang])}</span><span class="period">{period}</span></div>{stack}{bullets}</div>')


def _period(value: str, lang: str) -> str:
    y, m = _month(value)
    return f"{m:02d}.{y}" if lang == "ru" else f"{MONTHS_EN[m - 1]} {y}"


# --- PDF ---

def pdf_pages(data: bytes) -> int:
    """Page count without a PDF library: Chromium writes page objects uncompressed."""
    leaves = len(re.findall(rb"/Type\s*/Page(?![s\w])", data))
    if leaves:
        return leaves
    counts = [int(c) for c in re.findall(rb"/Count\s+(\d+)", data)]
    return max(counts, default=0)


def fit_pdf(print_pdf: Callable[[bool], int]) -> tuple[int, bool]:
    """Choose the layout. `print_pdf(compact)` prints the PDF and returns its page count. The compact layout
    stays only if it brings the CV to one page or into the limit. Returns (pages, compact); the last PDF
    printed is the chosen one."""
    pages = print_pdf(False)
    if pages == 1:
        return 1, False
    compact_pages = print_pdf(True)
    if compact_pages == 1 or compact_pages <= MAX_PAGES < pages:
        return compact_pages, True
    return print_pdf(False), False


def find_edge() -> Path:
    for path in EDGE_PATHS:
        if path.exists():
            return path
    raise FileNotFoundError("Microsoft Edge не найден: " + ", ".join(map(str, EDGE_PATHS)))


def render_pdf(html_path: Path, pdf_path: Path, timeout: float = 60) -> int:
    """Print an HTML file to PDF; returns the page count. A throwaway profile, so an open Edge window
    does not swallow the command."""
    profile = Path(tempfile.mkdtemp(prefix="jobbot-edge-"))
    pdf_path = pdf_path.resolve()
    pdf_path.unlink(missing_ok=True)
    try:
        subprocess.run([
            str(find_edge()), "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
            f"--user-data-dir={profile}", "--no-pdf-header-footer", "--print-to-pdf-no-header",
            f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri(),
        ], timeout=timeout, capture_output=True, check=False)
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise RuntimeError(f"Edge не создал {pdf_path.name}")
    return pdf_pages(pdf_path.read_bytes())
