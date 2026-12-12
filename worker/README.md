# kura-worker

Python worker that runs on your PC. It claims jobs from the Supabase queue,
extracts content (captions, articles, audio transcription) and writes summaries
and tags back.

```bash
uv sync
uv run --env-file .env kura-worker   # Ctrl+C to stop
uv run kura-worker --version
uv run pytest                        # needs `npx supabase start`
```

Configuration lives in environment variables; see the root README.

## How the queue works

The worker connects straight to Postgres (`DATABASE_URL`) and uses only the
functions from the `job_queue` migration. The API roles cannot call them.

- `claim_job` takes the next ready job with `FOR UPDATE SKIP LOCKED`, so
  several workers never get the same job.
- `complete_job` marks the job and its item as done.
- `fail_job` either retries later (30 s, 60 s, 120 s… doubling per attempt, at
  most one hour) or fails for good after 5 attempts. Raise `PermanentJobError`
  from a handler to fail at once with a message for the user; any other
  exception is retried.
- `worker_heartbeat` runs every 30 s on its own thread. It tells the web app
  the worker is on and renews the 15-minute lease of the job in progress. If
  the worker dies, another one takes the job once the lease expires.

Until the extractors land (phase 1, T6) every job fails with "Content
extraction is not available yet."
