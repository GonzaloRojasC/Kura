"""The job loop: claim a job, process it, report the outcome, repeat."""

import logging
import sqlite3
import threading
import time
from collections.abc import Callable
from datetime import timedelta

from . import __version__
from .config import Settings
from .errors import PermanentJobError, ProviderLimitError, is_unavailable
from .extract import Extraction
from .queue import ClaimedJob, JobQueue, LeaseLostError

log = logging.getLogger(__name__)

# Errors are shown to the user next to the item; keep them readable.
MAX_ERROR_LENGTH = 1000

# A handler returns what it extracted (saved on the item), or None.
Handler = Callable[[ClaimedJob], Extraction | None]

__all__ = ["PermanentJobError", "Worker"]


class JobTimeoutError(Exception):
    """The handler ran past the job time limit."""


class Worker:
    def __init__(
        self,
        settings: Settings,
        queue: JobQueue,
        handler: Handler,
        *,
        idle_task: Callable[[], None] | None = None,
        idle_interval: timedelta = timedelta(minutes=10),
    ) -> None:
        """`idle_task` runs when the queue is empty, at most once per `idle_interval`."""
        self._settings = settings
        self._queue = queue
        self._handler = handler
        self._idle_task = idle_task
        self._idle_interval = idle_interval.total_seconds()
        self._idle_ran_at: float | None = None
        self._stopping = threading.Event()
        self._current_job_id: int | None = None
        self._heartbeat_thread: threading.Thread | None = None

    def run_once(self) -> bool:
        """Processes one job. Returns False when the queue had nothing ready."""
        worker_id = self._settings.worker_id
        job = self._queue.claim(worker_id)
        if job is None:
            return False

        self._current_job_id = job.job_id
        log.info(
            "processing job %s (%s, attempt %s)",
            job.job_id,
            job.canonical_url,
            job.attempts,
        )
        try:
            self._process(job)
        except LeaseLostError as error:
            # complete / fail refused: the lease expired (the PC slept, or the worker
            # stalled) and another claim took the job over, or its item was deleted.
            log.warning("job %s is no longer ours, dropping it: %s", job.job_id, error)
        finally:
            self._current_job_id = None
        return True

    def _process(self, job: ClaimedJob) -> None:
        worker_id = self._settings.worker_id
        try:
            extraction = self._call_handler(job)
        except ProviderLimitError as error:
            until = self._queue.pause(_truncate(str(error)), job.job_id, worker_id)
            log.warning("the model hit its usage limit; queue paused until %s", until)
        except PermanentJobError as error:
            self._queue.fail(
                job.job_id,
                worker_id,
                _truncate(str(error)),
                retryable=False,
                unavailable=is_unavailable(error),
            )
            log.warning("job %s failed for good: %s", job.job_id, error)
        except Exception as error:
            status = self._queue.fail(
                job.job_id,
                worker_id,
                _truncate(f"{type(error).__name__}: {error}"),
                retryable=True,
            )
            log.exception("job %s failed (%s)", job.job_id, status)
        else:
            if extraction is not None and not self._queue.save_extraction(
                job.job_id, worker_id, extraction
            ):
                log.info("job %s: same content as a saved link, merged", job.job_id)
                return
            self._queue.complete(job.job_id, worker_id)
            log.info("job %s done", job.job_id)

    def _call_handler(self, job: ClaimedJob) -> Extraction | None:
        """Runs the handler on its own thread so a hung one cannot block the loop.

        Python cannot kill a thread: past the time limit the job is failed and
        the thread is left to finish on its own; whatever it returns is ignored.
        """
        outcome: dict[str, object] = {}
        finished = threading.Event()

        def target() -> None:
            try:
                outcome["result"] = self._handler(job)
            except Exception as error:  # noqa: BLE001 - re-raised on the loop thread
                outcome["error"] = error
            finally:
                finished.set()

        threading.Thread(
            target=target, name=f"kura-job-{job.job_id}", daemon=True
        ).start()
        if not finished.wait(self._settings.job_timeout):
            raise JobTimeoutError(
                f"Processing took longer than {_duration(self._settings.job_timeout)}."
            )
        if "error" in outcome:
            raise outcome["error"]
        return outcome.get("result")

    def run(self) -> None:
        """Processes jobs until stop() is called."""
        log.info("kura-worker %s started as %r", __version__, self._settings.worker_id)
        self.start_heartbeat()
        try:
            while not self._stopping.is_set():
                try:
                    worked = self.run_once()
                except sqlite3.Error as error:
                    # Locked or unexpected database error: never die, wait and retry.
                    log.warning("database error, retrying: %s", error)
                    worked = False
                if not worked:
                    self.run_idle_task()
                    self._stopping.wait(self._settings.poll_interval)
        finally:
            self.stop()
            log.info("kura-worker stopped")

    def run_idle_task(self) -> None:
        """Background chores (the source recheck); a failure is logged, never raised."""
        if self._idle_task is None:
            return
        now = time.monotonic()
        if (
            self._idle_ran_at is not None
            and now - self._idle_ran_at < self._idle_interval
        ):
            return
        self._idle_ran_at = now
        try:
            self._idle_task()
        except Exception:
            log.exception("background task failed")

    def start_heartbeat(self) -> None:
        if self._heartbeat_thread is None:
            self._heartbeat_thread = threading.Thread(
                target=self._beat, name="kura-heartbeat", daemon=True
            )
            self._heartbeat_thread.start()

    def stop(self) -> None:
        self._stopping.set()
        thread = self._heartbeat_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)

    def _beat(self) -> None:
        # First beat right away, so the web app sees the worker as soon as it starts.
        while True:
            try:
                self._queue.heartbeat(
                    self._settings.worker_id, __version__, self._current_job_id
                )
            except Exception as error:
                log.warning("heartbeat failed: %s", error, exc_info=True)
            if self._stopping.wait(self._settings.heartbeat_interval):
                return


def _truncate(message: str) -> str:
    # NUL characters break text search and some clients.
    message = message.replace("\x00", "")
    return (
        message
        if len(message) <= MAX_ERROR_LENGTH
        else message[: MAX_ERROR_LENGTH - 1] + "…"
    )


def _duration(seconds: float) -> str:
    if seconds >= 60 and seconds % 60 == 0:
        minutes = int(seconds // 60)
        return f"{minutes} minute" + ("s" if minutes != 1 else "")
    return f"{seconds:g} seconds"
