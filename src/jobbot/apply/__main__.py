"""Application helper for the `otklik` Claude Code skill.

  python -m jobbot.apply fetch <url>                     vacancy text -> applications/<id>/vacancy.txt + vacancy.json
  python -m jobbot.apply manual --company C --title T [--url U]
                                                         pasted vacancy: folder + keys -> <folder>/vacancy.json
  python -m jobbot.apply render <folder>                 cv-ru.json / cv-en.json -> PDF
  python -m jobbot.apply check <folder>                  facts, numbers, technologies, contacts, stamps
"""

import argparse
import base64
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

import yaml

from jobbot.apply.check import check_application
from jobbot.apply.fetch import Unsupported, application_id, fetch_vacancy, tracker_keys
from jobbot.apply.master import load_master
from jobbot.apply.render import build_html, render_pdf
from jobbot.http import PoliteSession
from jobbot.vacancy import Vacancy

ROOT = Path(__file__).resolve().parents[3]
APPLY = ROOT / "config" / "apply"
APPLICATIONS = ROOT / "applications"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m jobbot.apply", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("fetch").add_argument("url")
    manual = sub.add_parser("manual")
    manual.add_argument("--company", required=True)
    manual.add_argument("--title", required=True)
    manual.add_argument("--url", default="")
    sub.add_parser("render").add_argument("folder", type=Path)
    sub.add_parser("check").add_argument("folder", type=Path)
    args = parser.parse_args()
    {"fetch": fetch, "manual": manual_keys, "render": render, "check": check}[args.command](args)


def fetch(args) -> None:
    try:
        v = fetch_vacancy(args.url, PoliteSession(pause=(2, 5)))
    except Unsupported as e:
        sys.exit(f"UNSUPPORTED: {e}")
    folder = _save(v)
    print(f"folder: {folder}\ntitle: {v.title}\ncompany: {v.company}\nchars: {len(v.text)}")


def manual_keys(args) -> None:
    """The owner pasted the text: the skill writes vacancy.txt itself, this gives the folder and keys."""
    v = Vacancy("manual", "", args.url, args.title, args.company, None, None, "", None)
    folder = _save(v, write_text=False)
    print(f"folder: {folder}")


def _save(v: Vacancy, write_text: bool = True) -> Path:
    folder = APPLICATIONS / application_id(v.company, v.title, date.today())
    folder.mkdir(parents=True, exist_ok=True)
    if write_text:
        head = "\n".join(x for x in [v.title, v.company, v.url] if x)
        (folder / "vacancy.txt").write_text(f"{head}\n\n{v.text}\n", encoding="utf-8")
    meta = {"title": v.title, "company": v.company, "url": v.url, "keys": tracker_keys(v)}
    (folder / "vacancy.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return folder


def render(args) -> None:
    master = load_master(APPLY / "master.yaml")
    contacts = _contacts()
    photo = APPLY / "photo.local.jpg"
    photo_uri = "data:image/jpeg;base64," + base64.b64encode(photo.read_bytes()).decode() if photo.exists() else None
    if not photo_uri:
        print(f"WARNING: нет {photo.name} — резюме без фото")
    with tempfile.TemporaryDirectory(prefix="jobbot-cv-") as tmp:  # HTML holds contacts: never in the repo
        for lang in ("ru", "en"):
            cv = json.loads((args.folder / f"cv-{lang}.json").read_text(encoding="utf-8"))
            html = Path(tmp) / f"cv-{lang}.html"
            pdf = args.folder / f"{master.variant(cv.get('variant')).file_stem}_{lang.upper()}.pdf"
            html.write_text(build_html(cv, master, contacts, photo_uri), encoding="utf-8")
            pages, note = render_pdf(html, pdf), ""
            if pages > 1:  # a few lines over: try the compact layout, keep it if it fits on one page
                html.write_text(build_html(cv, master, contacts, photo_uri, compact=True), encoding="utf-8")
                if render_pdf(html, pdf) == 1:
                    pages, note = 1, " (компактная вёрстка)"
                else:
                    html.write_text(build_html(cv, master, contacts, photo_uri), encoding="utf-8")
                    render_pdf(html, pdf)
            print(f"{pdf}: {pages} стр.{note}")


def check(args) -> None:
    master = load_master(APPLY / "master.yaml")
    vocab = yaml.safe_load((APPLY / "tech_vocab.yaml").read_text(encoding="utf-8"))["terms"]
    stamps = yaml.safe_load((APPLY / "stamps.yaml").read_text(encoding="utf-8"))
    issues = check_application(args.folder, master, vocab, stamps, _contacts(), date.today())
    for issue in issues:
        print(f"{issue.level.upper()}: {issue.message}")
    errors = sum(i.level == "error" for i in issues)
    print(f"errors={errors} warnings={len(issues) - errors}")
    sys.exit(1 if errors else 0)


def _contacts() -> dict:
    path = APPLY / "contacts.local.yaml"
    if not path.exists():
        print(f"WARNING: нет {path.name} — контактов в резюме не будет")
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


if __name__ == "__main__":
    main()
