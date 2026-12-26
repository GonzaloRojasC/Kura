"""Errors that decide how a failed job is reported."""

import re


class PermanentJobError(Exception):
    """Processing can never succeed for this item; do not retry it.

    Its message is shown to the user, so write it for a person.
    """


class SourceUnavailableError(PermanentJobError):
    """The link's page is private or no longer exists; the item stays saved."""


# HTTP answers that mean the page is private or gone, not that Kura failed.
UNAVAILABLE_STATUSES = frozenset({401, 403, 404, 410, 451})


def is_unavailable(error: Exception) -> bool:
    return isinstance(error, SourceUnavailableError) or (
        getattr(error, "status", None) in UNAVAILABLE_STATUSES
    )


class ProviderLimitError(Exception):
    """The model refused for usage limits (tokens, quota, rate); wait, don't fail."""


# HTTP answers a model gives when it is out of tokens, over quota or overloaded.
LIMIT_STATUSES = frozenset({402, 429, 529})
_LIMIT_TEXT = re.compile(
    r"rate.?limit|usage limit|limit reached|quota|credit balance|insufficient"
    r"|out of (?:tokens|credits)|overloaded",
    re.IGNORECASE,
)


def is_limit(status: int | None, text: str | None) -> bool:
    return status in LIMIT_STATUSES or bool(text and _LIMIT_TEXT.search(text))
