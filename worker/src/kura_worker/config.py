"""Worker settings, read from environment variables."""

import math
import socket
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    # Identifies this worker in heartbeats and job locks; one worker per computer.
    worker_id: str
    # Seconds to wait before looking for work again when the queue is empty.
    poll_interval: float = 5.0
    # Seconds between heartbeats. Must stay well under the 15-minute job lease.
    heartbeat_interval: float = 30.0
    # Seconds a job may run before the worker gives up on it and retries later.
    job_timeout: float = 600.0

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        database_url = env.get("DATABASE_URL")
        if not database_url:
            raise ValueError(
                "DATABASE_URL must be set to the Supabase Postgres connection string"
            )
        return cls(
            database_url=database_url,
            worker_id=env.get("KURA_WORKER_ID") or socket.gethostname(),
            poll_interval=_seconds(env, "KURA_POLL_INTERVAL", cls.poll_interval),
            heartbeat_interval=_seconds(
                env, "KURA_HEARTBEAT_INTERVAL", cls.heartbeat_interval
            ),
            job_timeout=_seconds(env, "KURA_JOB_TIMEOUT", cls.job_timeout),
        )


def _seconds(env: Mapping[str, str], name: str, default: float) -> float:
    """A positive, finite number of seconds; zero would make the loops spin."""
    raw = env.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number of seconds, got {raw!r}")
    return value
