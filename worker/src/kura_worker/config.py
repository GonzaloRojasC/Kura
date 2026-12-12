"""Worker settings, read from environment variables."""

import math
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field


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
    # Optional cheaper writer tried before Claude: any chat API in the OpenAI
    # format, such as a local OmniRoute. Unset means Claude only.
    llm_base_url: str | None = None
    llm_api_key: str | None = field(default=None, repr=False)
    llm_model: str | None = None
    # Seconds to wait for that writer before falling back to Claude.
    llm_timeout: float = 60.0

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
            llm_base_url=_llm_base_url(env),
            llm_api_key=env.get("KURA_LLM_API_KEY") or None,
            llm_model=env.get("KURA_LLM_MODEL") or None,
            llm_timeout=_seconds(env, "KURA_LLM_TIMEOUT", cls.llm_timeout),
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


def _llm_base_url(env: Mapping[str, str]) -> str | None:
    """The cheaper writer needs both its address and its model, or neither."""
    base_url = env.get("KURA_LLM_BASE_URL") or None
    model = env.get("KURA_LLM_MODEL") or None
    if base_url and not model:
        raise ValueError("KURA_LLM_MODEL must be set when KURA_LLM_BASE_URL is set")
    if model and not base_url:
        raise ValueError("KURA_LLM_BASE_URL must be set when KURA_LLM_MODEL is set")
    if base_url and not base_url.startswith(("http://", "https://")):
        raise ValueError(
            f"KURA_LLM_BASE_URL must start with http:// or https://, got {base_url!r}"
        )
    return base_url
