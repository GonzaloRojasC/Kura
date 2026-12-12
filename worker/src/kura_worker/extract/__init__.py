"""Turn a captured link into text and metadata."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..synthesis import Synthesis


@dataclass(frozen=True)
class Extraction:
    """What the worker learned about a link; saved onto the item."""

    title: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    thumbnail_url: str | None = None
    content_md: str | None = None
    language: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    # Filled in by the pipeline after extraction.
    synthesis: "Synthesis | None" = None
