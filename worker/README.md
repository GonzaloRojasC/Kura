# kura-worker

Python worker that runs on your PC. It claims jobs from the Supabase queue,
extracts content (captions, articles, audio transcription) and writes summaries
and tags back.

```bash
uv sync
uv run kura-worker
uv run pytest
```
