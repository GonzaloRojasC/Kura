"""Speech to text on this computer with faster-whisper.

The model downloads once into the data folder. It runs on the GPU when its
CUDA libraries are installed, otherwise on the CPU, which is fast enough for
short posts (45 s of audio in about 12 s with the small model).
"""

import logging
import threading
from pathlib import Path

from .extract.video import Transcript

log = logging.getLogger(__name__)

MODEL = "small"


def _whisper(model: str, device: str, compute_type: str, download_root: str):
    from faster_whisper import WhisperModel

    return WhisperModel(
        model, device=device, compute_type=compute_type, download_root=download_root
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
        self._lock = threading.Lock()

    def _load(self, gpu: bool):
        device, compute = ("cuda", "float16") if gpu else ("cpu", "int8")
        self._dir.mkdir(parents=True, exist_ok=True)
        self._model = self._factory(self._name, device, compute, str(self._dir))
        log.info("Whisper %s loaded on %s", self._name, device)

    def _run(self, audio: Path) -> Transcript:
        segments, info = self._model.transcribe(str(audio), vad_filter=True)
        text = " ".join(s.text.strip() for s in segments).strip()
        return Transcript(text=text, language=info.language, engine="local")

    def transcribe(self, audio: Path) -> Transcript:
        with self._lock:
            if self._model is None:
                self._load(self._has_gpu())
            try:
                return self._run(audio)
            except RuntimeError as error:
                # A GPU without its CUDA libraries fails on first use: go to the CPU.
                if (
                    "cuda" not in str(error).lower()
                    and "cublas" not in str(error).lower()
                ):
                    raise
                log.warning("Whisper on the GPU failed (%s); using the CPU", error)
                self._load(False)
                return self._run(audio)
