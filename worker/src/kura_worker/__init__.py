"""Kura extraction worker.

Runs on the owner's PC, claims capture jobs from Supabase and turns links
into transcripts, summaries and tags.
"""

__version__ = "0.1.0"


def main(argv: list[str] | None = None) -> None:
    import argparse
    import logging
    import os
    import signal

    from .config import Settings
    from .queue import ClaimedJob, JobQueue
    from .worker import PermanentJobError, Worker

    parser = argparse.ArgumentParser(
        prog="kura-worker", description="Process links saved in Kura."
    )
    parser.add_argument(
        "--version", action="version", version=f"kura-worker {__version__}"
    )
    parser.parse_args(argv)

    try:
        settings = Settings.from_env(os.environ)
    except ValueError as error:
        parser.exit(2, f"kura-worker: {error}\n")

    def process(job: ClaimedJob) -> None:
        # Extractors arrive in phase 1, T6; until then items fail with a clear message.
        raise PermanentJobError("Content extraction is not available yet.")

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    queue = JobQueue(settings.database_url)
    worker = Worker(settings, queue, process)
    signal.signal(signal.SIGINT, lambda *_: worker.stop())
    signal.signal(signal.SIGTERM, lambda *_: worker.stop())
    try:
        worker.run()
    finally:
        queue.close()
