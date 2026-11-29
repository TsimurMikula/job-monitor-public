"""The same vacancy from another source: Habr/hh links in posts, reposts in other channels,
same company + title elsewhere. A link match is a duplicate anywhere; a fuzzy match (company + title,
text) only when it came from another feed, so two Habr vacancies of one company stay separate."""

import hashlib
import re
from datetime import datetime

from jobbot.vacancy import Vacancy

CANONICAL = [
    ("habr", re.compile(r"career\.habr\.com/vacancies/(\d+)")),
    ("hh", re.compile(r"(?:hh\.ru|rabota\.by)/vacancy/(\d+)")),
    ("linkedin", re.compile(r"linkedin\.com/jobs/(?:view/(?:[^/?#]*-)?|\S*?[?&]currentJobId=)(\d+)")),
]
TEXT_PREFIX = 300  # reposts often differ only in the channel footer
MIN_TEXT = 40  # shorter texts are too generic to compare


Dups = dict[str, dict[str, datetime]]  # key -> feed -> first seen


def is_duplicate(v: Vacancy, dups: Dups) -> bool:
    feed = _feed(v)
    for key in dedup_keys(v):
        feeds = dups.get(key, {})
        if key.startswith("url:") and feeds or any(f != feed for f in feeds):
            return True
    return False


def remember(v: Vacancy, dups: Dups, when: datetime) -> None:
    for key in dedup_keys(v):
        dups.setdefault(key, {}).setdefault(_feed(v), when)


def _feed(v: Vacancy) -> str:
    """Habr is one feed; every Telegram channel is its own."""
    return f"telegram:{v.source_id.split('/')[0]}" if v.source == "telegram" else v.source


def dedup_keys(v: Vacancy) -> list[str]:
    keys = []
    for url in [v.url, *v.links]:
        for name, pattern in CANONICAL:
            if m := pattern.search(url):
                keys.append(f"url:{name}:{m[1]}")
    if v.company:
        keys.append(f"ct:{_norm(v.company)}|{_norm(v.title)}")
    text = _norm(re.sub(r"#\w+", "", v.text))
    if len(text) >= MIN_TEXT:
        keys.append("tx:" + hashlib.sha1(text[:TEXT_PREFIX].encode()).hexdigest()[:16])
    return list(dict.fromkeys(keys))


def _norm(s: str) -> str:
    """Lowercase letters and digits only: ignores emoji, punctuation, spacing."""
    return re.sub(r"[\W_]+", "", s.lower())
