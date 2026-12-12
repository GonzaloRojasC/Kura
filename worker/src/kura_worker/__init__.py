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
    import warnings

    # urllib3 warns that its optional SOCKS support is missing; Kura uses no proxy.
    warnings.filterwarnings("ignore", message="SOCKS support")

    from .config import Settings
    from .extract.fetch import SafeFetcher
    from .extract.router import ContentExtractor
    from .extract.youtube import youtube_transcripts
    from .pipeline import Pipeline
    from .queue import JobQueue
    from .synthesis import (
        AgentSdkSynthesizer,
        FallbackSynthesizer,
        OpenAICompatibleSynthesizer,
    )
    from .worker import Worker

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

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    queue = JobQueue(settings.database_url)
    fetcher = SafeFetcher()
    writers = []
    if settings.llm_base_url and settings.llm_model:
        writers.append(
            OpenAICompatibleSynthesizer(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                model=settings.llm_model,
                timeout=settings.llm_timeout,
            )
        )
        logging.getLogger(__name__).info(
            "Summaries try %s first, then Claude", settings.llm_model
        )
    writers.append(AgentSdkSynthesizer())
    handler = Pipeline(
        ContentExtractor(fetcher, youtube_transcripts()), FallbackSynthesizer(writers)
    )
    worker = Worker(settings, queue, handler)
    signal.signal(signal.SIGINT, lambda *_: worker.stop())
    signal.signal(signal.SIGTERM, lambda *_: worker.stop())
    try:
        worker.run()
    finally:
        fetcher.close()
        queue.close()
