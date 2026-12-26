"""Social preview titles cleaned up into something a person would call the post.

Instagram serves `Name en Instagram: "caption"`; Facebook often puts its view
and reaction counter before the post text.
"""

import re

MAX_TITLE = 90

_INSTAGRAM = re.compile(
    r"^(?P<who>[^\n]{1,80}?) (?:en|on) Instagram\s*:\s*[\"“](?P<caption>.+?)[\"”]?\s*$",
    re.DOTALL,
)
_COUNTER = re.compile(
    r"^[\d.,]+\s*(?:mil|mill\.?|millones|k|m)?\s*"
    r"(?:reproducciones|visualizaciones|views|plays)\b[^|]*\|\s*(?P<rest>.+)$",
    re.DOTALL | re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s|\n")


def clean_title(
    title: str | None, author: str | None, source: str | None
) -> tuple[str | None, str | None]:
    """(title, author) with the source's wrapper removed; other sources unchanged."""
    if not title:
        return title, author
    if source == "instagram" and (match := _INSTAGRAM.match(title.strip())):
        return _short(match["caption"]), author or match["who"].strip()
    if source == "facebook" and (match := _COUNTER.match(title.strip())):
        return _short(match["rest"]), author
    return title, author


def _short(text: str) -> str:
    first = _SENTENCE_END.split(text.strip(), maxsplit=1)[0].strip()
    if len(first) <= MAX_TITLE:
        return first
    cut = first[:MAX_TITLE].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut + "…"
