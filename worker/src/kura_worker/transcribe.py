"""Speech to text on this computer with faster-whisper.

The model downloads once into the data folder. It runs on the GPU when its
CUDA libraries are installed, otherwise on the CPU, which is fast enough for
short posts (45 s of audio in about 12 s with the small model).
"""

import logging
import os
import threading
from pathlib import Path

from .extract.video import Transcript

log = logging.getLogger(__name__)

MODEL = "small"


def _whisper(model: str, device: str, compute_type: str, download_root: str):
    from faster_whisper import WhisperModel

    options = {}
    if device == "cpu":
        # Half the cores: the computer stays usable while a video is transcribed.
        options["cpu_threads"] = max(1, (os.cpu_count() or 2) // 2)
    return WhisperModel(
        model,
        device=device,
        compute_type=compute_type,
        download_root=download_root,
        **options,
    )


def _has_gpu() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001 - no CUDA means CPU
        return False


class LocalWhisper:
    def __init__(
        self,
        models_dir: Path,
        model: str = MODEL,
        factory=_whisper,
        has_gpu=_has_gpu,
    ) -> None:
        self._dir = models_dir
        self._name = model
        self._factory = factory
        self._has_gpu = has_gpu
        self._model = None
        self._on_gpu = False
        self._lock = threading.Lock()

    def _load(self, gpu: bool):
        device, compute = ("cuda", "float16") if gpu else ("cpu", "int8")
        self._dir.mkdir(parents=True, exist_ok=True)
        self._model = None
        self._model = self._factory(self._name, device, compute, str(self._dir))
        self._on_gpu = gpu
        log.info("Whisper %s loaded on %s", self._name, device)

    def _run(self, audio: Path) -> Transcript:
        # Greedy decoding and skipping silence: far less work, nearly the same text.
        segments, info = self._model.transcribe(
            str(audio), vad_filter=True, beam_size=1, condition_on_previous_text=False
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        return Transcript(text=text, language=info.language, engine="local")

    def transcribe(self, audio: Path) -> Transcript:
        with self._lock:
            if self._model is None and self._has_gpu():
                try:
                    self._load(True)
                except Exception as error:  # noqa: BLE001 - a GPU that cannot load: use the CPU
                    log.warning(
                        "Whisper could not load on the GPU (%s); using the CPU", error
                    )
                    self._has_gpu = lambda: False
            if self._model is None:
                self._load(False)
            try:
                return self._run(audio)
            except RuntimeError as error:
                if not (self._on_gpu and _is_gpu_error(error)):
                    raise
                # Missing CUDA libraries or no memory left: the CPU from now on.
                log.warning("Whisper on the GPU failed (%s); using the CPU", error)
                self._has_gpu = lambda: False
                self._load(False)
                return self._run(audio)


def _is_gpu_error(error: Exception) -> bool:
    text = str(error).lower()
    return any(word in text for word in ("cuda", "cublas", "cudnn", "out of memory"))


GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_MODEL = "whisper-large-v3-turbo"
# Groq's free tier takes files up to 25 MB.
GROQ_MAX_BYTES = 25 * 1024 * 1024
_LANGUAGE_CODES = {"spanish": "es", "english": "en", "portuguese": "pt", "french": "fr"}


class GroqWhisper:
    """Groq's hosted Whisper (free tier): fast, used only with a key."""

    def __init__(
        self,
        api_key: str,
        session=None,
        timeout: float = 120.0,
        max_bytes: int = GROQ_MAX_BYTES,
    ) -> None:
        if session is None:
            import requests

            session = requests.Session()
        self._key = api_key
        self._session = session
        self._timeout = timeout
        self._max = max_bytes

    def transcribe(self, audio: Path) -> Transcript:
        if audio.stat().st_size > self._max:
            raise RuntimeError("audio too large for Groq")
        with audio.open("rb") as file:
            response = self._session.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {self._key}"},
                data={"model": GROQ_MODEL, "response_format": "verbose_json"},
                files={"file": (audio.name, file)},
                timeout=self._timeout,
            )
        if response.status_code != 200:
            raise RuntimeError(f"Groq answered {response.status_code}")
        body = response.json()
        language = str(body.get("language") or "").lower()
        return Transcript(
            text=str(body.get("text") or "").strip(),
            language=_LANGUAGE_CODES.get(
                language, language if len(language) == 2 else None
            ),
            engine="groq",
        )


class FallbackTranscriber:
    """Tries each transcriber in order; the next one runs when one fails."""

    def __init__(self, transcribers) -> None:
        self._chain = list(transcribers)

    def transcribe(self, audio: Path) -> Transcript:
        error: Exception | None = None
        for transcriber in self._chain:
            try:
                return transcriber.transcribe(audio)
            except Exception as exc:  # noqa: BLE001 - try the next one
                log.warning("%s failed: %s", type(transcriber).__name__, exc)
                error = exc
        raise error or RuntimeError("no transcriber configured")
