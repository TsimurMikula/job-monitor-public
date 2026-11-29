from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Vacancy:
    """One job posting, normalized from any source."""

    source: str
    source_id: str
    url: str
    title: str
    company: str | None
    location: str | None
    remote: bool | None
    text: str
    posted_at: datetime | None
    skills: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)  # external links found in the text

    @property
    def key(self) -> str:
        """Dedup key: unique across sources."""
        return f"{self.source}:{self.source_id}"
