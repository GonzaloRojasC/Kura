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

A job that runs longer than `KURA_JOB_TIMEOUT` (10 minutes) is failed and
retried later, so a stuck download cannot block the worker.

## What gets extracted

| Link | How | Saved on the item |
|---|---|---|
| YouTube video (`watch`, `shorts`, `live`, `embed`) | oEmbed for the details, captions with `youtube-transcript-api` (manual before automatic, Spanish, then English, then any) | title, channel, thumbnail, captions as one timestamped paragraph per minute |
| Any other page | `trafilatura` for the article text and metadata | title, author, date, image, language, text as Markdown |
| Pages that only serve preview tags (Instagram, TikTok, X…) | the same, falling back to the preview description | title, image, description as the text |

A video without captions is still saved with its details. Pages that are not
HTML (PDFs, images) fail with a message for now.

## Summaries, key points and tags

After extraction, `synthesis.py` asks Claude (Haiku) for a summary, up to six
key points, a few tags and a content type (`tutorial`, `news`, `job_offer`,
`opinion`, `resource`, `other`). It runs through the Claude Agent SDK with your
own Claude Code login on this PC, so sign in once with `claude` first. If
`ANTHROPIC_API_KEY` is set, the SDK uses that key instead (billed per use).

The answer is checked with pydantic. One that does not fit fails the item for
good with a visible error; a rate limit or an outage is retried later.

Claude runs isolated: no tools, an empty working directory, and none of your
Claude Code settings, `CLAUDE.md`, hooks, MCP servers or plugins. Saved pages
may contain text written to steer an AI, so the content is fenced as data and
the model can only answer.

### Free models first (optional)

To spend less of your Claude usage, the worker can first ask any chat API in
the OpenAI format, such as a local [OmniRoute](https://github.com/diegosouzapw/OmniRoute)
that rotates free models. Add to `worker/.env`:

| Variable | Example | Meaning |
|---|---|---|
| `KURA_LLM_BASE_URL` | `http://127.0.0.1:<port>/v1` | The API's address, up to `/v1` |
| `KURA_LLM_MODEL` | `free-combo` | The model or combo name to ask for |
| `KURA_LLM_API_KEY` | | Its key, if it needs one |
| `KURA_LLM_TIMEOUT` | `60` | Seconds to wait before falling back |

The same prompt, the same fence and the same pydantic check apply. Any failure
(the API is off, a rate limit, an answer that does not fit) falls back to Claude
for that item, and the log says why. Each item records who wrote its summary in
`metadata.synthesized_by` (`openai-compatible:<model>` or `claude:haiku`).

If you run OmniRoute, keep it listening on `127.0.0.1` only, so nobody on your
network can use your provider keys through it.

## Network safety

Links arrive from the share sheet, so the worker treats them as untrusted.
`extract/fetch.py` resolves every host and refuses private, loopback,
link-local and other non-public addresses before connecting, on every
redirect, and connects to the address it checked. It ignores proxy settings,
gives up on pages over 5 MB or slower than 60 seconds, and follows at most five
redirects.
