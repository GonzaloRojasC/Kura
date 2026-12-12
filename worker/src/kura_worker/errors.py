"""Errors that decide how a failed job is reported."""


class PermanentJobError(Exception):
    """Processing can never succeed for this item; do not retry it.

    Its message is shown to the user, so write it for a person.
    """
