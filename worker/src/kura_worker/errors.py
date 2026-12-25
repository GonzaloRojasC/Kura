"""Errors that decide how a failed job is reported."""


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
