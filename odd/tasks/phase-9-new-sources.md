# Phase 9 — New sources
Objective: read what is said in videos without captions (Facebook, Instagram, TikTok, LinkedIn, X, Threads, captionless YouTube), on the PC, through the existing queue. Branch: `main` (trunk). Delivery: work-unit commits, push after checks. Test runner: `cd worker && uv run --no-sync pytest -q`.

## Specs
- S1 (roadmap S24) — Reels, TikTok, LinkedIn and similar posts: audio downloaded with yt-dlp on the PC and transcribed; processing stays on the PC ("mejor es ir por la opción de cola que ya íbamos manejando").
- S2 (roadmap S25) — Transcription: Groq Whisper (free tier) first, local faster-whisper as fallback, same pattern as the free-model layer. Groq runs only when the user sets a key (`KURA_GROQ_API_KEY`); without one, local only.
- S3 (roadmap S26) — "Y sí, que el audio se borre después de escribir. También si es video, también que se elimine, claro."
- S4 (roadmap L6) — "tal vez hay problemas de la captura de el titulo por ejemplo con publicaiones de fb [...] tomalo en cuenta". Facebook posts must get their real title (today: "7 mill. reproducciones · 21 mil reacciones | …").
- S5 — A video post that yt-dlp cannot read (login wall, removed, too long) still keeps its preview tags, as today; a transcription failure never fails the job.
- Assumptions: local model `small` on the CPU (int8) by default, the GPU when its CUDA libraries are present; audio longer than 30 minutes is not transcribed.

## Tasks
| ID | Specs | Route | Status | Evidence |
|---|---|---|---|---|
| T1 | S1, S3, S4, S5 | inline | done | 598 tests; real FB video: real title, author Skool, es transcript in 67 s (first model download, 464 MB), no audio left |
| T2 | S2 | inline | done | 604 tests; Groq not run live (no key) |
| T3 | S1 | inline | done | 606 tests; yt-dlp YouTube audio download works live (6.5 s) |
| T4 | S1–S5 | inline | done | RDD review-43ff6ecbbb119059 (granted) escalated after correction; all findings and the validator's regressions fixed; 614 tests |

T1: yt-dlp audio download in a throwaway folder + local faster-whisper + video-post extractor with yt-dlp's title, author, description. T2: Groq transcriber first, local fallback, settings. T3: captionless YouTube uses the audio path. T4: real links, docs, RDD, install.

## Log
- L1 (2026-12-25, user): "arrancá la fase 9, pero primero dime de que trata"
- L2 (2026-12-25): feasibility on the saved Facebook video (share/v/1QGNux91iZ): yt-dlp downloaded 360 KB m4a in 4.1 s, no login, and returned title "Deja de Ver Tutoriales. Empieza a Construir Agentes de IA.", uploader, description. faster-whisper `small` on CPU int8: 45 s of audio in 12.6 s, language es (p=1.0). GPU fails without cublas64_12.dll (needs nvidia-cublas-cu12 + cudnn, ~800 MB), so CPU is the default. PyAV 19 breaks faster-whisper 1.2.1 (`metadata_errors`), pinned `av>=14,<16`. No ffmpeg needed: yt-dlp keeps the native audio stream and PyAV decodes it.
- L3 (2026-12-25): T1 done. Video posts (facebook, instagram, tiktok, linkedin, x) go through yt-dlp + local Whisper; GPU attempt falls back to CPU on missing cublas; temp folder removed in every path.
- L4 (2026-12-25): live check on the saved Facebook link (share/v/1QGNux91iZ): title "Deja de Ver Tutoriales. Empieza a Construir Agentes de IA.", author Skool, transcript es, 17 s with the model cached. The title is right: the video is a Skool ad (same video id 2699262723842398, uploader_id 61575297481963, 2.3 M views); the old title was the view counter. README documents the video row, transcription and KURA_GROQ_API_KEY.
- L5 (2026-12-25): RDD (lineage review-43ff6ecbbb119059, granted) asked for one correction: R3-001 unknown duration downloaded without limit, R4-001 live streams not refused, R3-002 GPU load failure never fell back to CPU. Fixed (live/list refused before download, unknown length measured with PyAV after download, GPU load guarded). The targeted validator accepted the three fixes but found two regressions (REG-001 GPU failure after a successful run no longer fell back; REG-002 bad audio on the first run disabled the GPU) and stopped the lineage as escalated (terminal, not approved). Both regressions fixed with tests afterwards.
