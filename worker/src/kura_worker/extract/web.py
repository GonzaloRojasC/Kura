"""Any web page: the article text with trafilatura, or its preview tags."""

from datetime import UTC, datetime

import trafilatura
from trafilatura.metadata import extract_metadata
from trafilatura.utils import load_html

from ..errors import PermanentJobError
from . import Extraction
from .fetch import Fetcher
from .social import clean_title

HTML_TYPES = {"text/html", "application/xhtml+xml", ""}

# Enough for a long read; keeps the database row and the synthesis prompt sane.
MAX_CONTENT_CHARS = 200_000


def extract_web_page(
    url: str, fetcher: Fetcher, *, max_chars: int = MAX_CONTENT_CHARS
) -> Extraction:
    page = fetcher.get(url)
    if page.content_type not in HTML_TYPES:
        raise PermanentJobError(
            f"Kura can only read web pages for now; this link is {page.content_type}."
        )

    tree = load_html(page.body)
    meta = extract_metadata(tree, default_url=page.url) if tree is not None else None
    content = trafilatura.extract(
        page.body,
        url=page.url,
        output_format="markdown",
        include_comments=False,
        include_formatting=True,
        include_links=False,
    )
    description = meta.description if meta else None
    # Social posts usually serve only preview tags; their description is the post.
    content = content or description
    title, author = clean_title(
        meta.title if meta else None, meta.author if meta else None
    )
    if not content and not title:
        raise PermanentJobError("Kura could not find readable content on this page.")

    metadata: dict[str, object] = {"final_url": page.url}
    if meta and meta.sitename:
        metadata["site_name"] = meta.sitename
    if description and description != content:
        metadata["description"] = description
    if content and len(content) > max_chars:
        content = content[:max_chars]
        metadata["truncated"] = True

    return Extraction(
        title=title,
        author=author,
        published_at=_parse_date(meta.date if meta else None),
        thumbnail_url=meta.image if meta else None,
        content_md=content,
        language=meta.language if meta else None,
        metadata=metadata,
    )


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        return None
