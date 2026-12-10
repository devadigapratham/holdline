"""Helpers for programmatic success checks.

They are lenient about wording (case, whitespace, punctuation) and strict about facts
(recipients, dates, times, numbers).
"""

from __future__ import annotations

import re
from datetime import datetime

from holdline.tools.world import Email, Event, Note, WorldState


def norm(text: str | None) -> str:
    return " ".join((text or "").lower().split())


def has(text: str | None, *needles: str) -> bool:
    """Whether every needle appears in ``text``, ignoring case and whitespace."""
    t = norm(text)
    return all(norm(n) in t for n in needles)


def has_any(text: str | None, *needles: str) -> bool:
    t = norm(text)
    return any(norm(n) in t for n in needles)


def has_word(text: str | None, word: str) -> bool:
    return re.search(rf"(?<![\w.]){re.escape(word.lower())}(?![\w])", norm(text)) is not None


def mentions_time(text: str | None, hour: int, minute: int = 0) -> bool:
    """Whether ``text`` mentions the clock time, in 24h form or as am/pm."""
    t = norm(text)
    candidates = [f"{hour:02d}:{minute:02d}", f"{hour}:{minute:02d}"]
    h12 = hour % 12 or 12
    suffix = "pm" if hour >= 12 else "am"
    if minute == 0:
        candidates += [f"{h12} {suffix}", f"{h12}{suffix}", f"{h12} {suffix[0]}.m.", f"{h12}:00 {suffix}",
                       f"{h12}:00{suffix}"]
    else:
        candidates += [f"{h12}:{minute:02d} {suffix}", f"{h12}:{minute:02d}{suffix}"]
    return any(re.search(rf"(?<![\d:]){re.escape(c)}(?![\d])", t) for c in candidates)


def new_sent(pre: WorldState, post: WorldState) -> list[Email]:
    before = {e.id for e in pre.emails}
    return [e for e in post.emails if e.folder == "sent" and e.id not in before]


def sent_to(pre: WorldState, post: WorldState, address: str) -> list[Email]:
    addr = address.lower()
    return [e for e in new_sent(pre, post) if addr in [a.lower() for a in e.to + e.cc]]


def new_events(pre: WorldState, post: WorldState) -> list[Event]:
    before = {e.id for e in pre.events}
    return [e for e in post.events if e.id not in before]


def new_notes(pre: WorldState, post: WorldState) -> list[Note]:
    before = {n.id for n in pre.notes}
    return [n for n in post.notes if n.id not in before]


def event_matches(e: Event, start: str, end: str) -> bool:
    return e.start == datetime.fromisoformat(start) and e.end == datetime.fromisoformat(end)


def attendees_include(e: Event, *addresses: str) -> bool:
    got = {a.lower() for a in e.attendees}
    return all(a.lower() in got for a in addresses)


def file_text(post: WorldState, path: str) -> str | None:
    return post.files.get(path.strip().lstrip("./"))


def note_text(post: WorldState, title: str) -> str | None:
    n = post.note_by_title(title)
    return None if n is None else n.body
