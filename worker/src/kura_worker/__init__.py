"""Kura on the PC: a SQLite library, the extraction worker and the sync API.

`kura-server` serves the API and runs the worker that turns saved links into
transcripts, summaries and tags.
"""

__version__ = "0.1.0"


def main(argv: list[str] | None = None) -> None:
    from .cli import main as run

    run(argv)
