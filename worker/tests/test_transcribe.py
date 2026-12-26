from types import SimpleNamespace

import pytest

from kura_worker.transcribe import LocalWhisper


class FakeModel:
    def __init__(self, device, error=None):
        self.device = device
        self.error = error

    def transcribe(self, path, **options):
        self.options = options
        if self.error:
            raise self.error
        segments = [SimpleNamespace(text=" hola "), SimpleNamespace(text="mundo ")]
        return iter(segments), SimpleNamespace(language="es")


def test_transcribes_on_the_cpu_without_a_gpu(tmp_path):
    made = []

    def factory(name, device, compute, root):
        made.append((name, device, compute))
        return FakeModel(device)

    whisper = LocalWhisper(tmp_path / "models", factory=factory, has_gpu=lambda: False)

    result = whisper.transcribe(tmp_path / "a.m4a")
    whisper.transcribe(tmp_path / "b.m4a")

    assert (result.text, result.language, result.engine) == (
        "hola mundo",
        "es",
        "local",
    )
    assert made == [("small", "cpu", "int8")]  # loaded once


def test_falls_back_to_the_cpu_when_the_gpu_libraries_are_missing(tmp_path):
    made = []

    def factory(name, device, compute, root):
        made.append(device)
        error = (
            RuntimeError("Library cublas64_12.dll is not found")
            if device == "cuda"
            else None
        )
        return FakeModel(device, error)

    whisper = LocalWhisper(tmp_path / "models", factory=factory, has_gpu=lambda: True)

    assert whisper.transcribe(tmp_path / "a.m4a").text == "hola mundo"
    assert made == ["cuda", "cpu"]


def test_other_errors_are_not_hidden(tmp_path):
    whisper = LocalWhisper(
        tmp_path / "models",
        factory=lambda *a: FakeModel("cpu", RuntimeError("bad audio")),
        has_gpu=lambda: False,
    )

    with pytest.raises(RuntimeError, match="bad audio"):
        whisper.transcribe(tmp_path / "a.m4a")


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def test_groq_sends_the_audio_and_reads_the_text(tmp_path):
    from kura_worker.transcribe import GroqWhisper

    audio = tmp_path / "a.m4a"
    audio.write_bytes(b"audio")
    session = FakeSession(
        FakeResponse(200, {"text": " hola mundo ", "language": "spanish"})
    )

    result = GroqWhisper("gsk_test", session=session).transcribe(audio)

    assert (result.text, result.language, result.engine) == ("hola mundo", "es", "groq")
    [(url, kwargs)] = session.calls
    assert url == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert kwargs["headers"]["Authorization"] == "Bearer gsk_test"
    assert kwargs["data"]["model"] == "whisper-large-v3-turbo"


def test_groq_errors_are_raised(tmp_path):
    from kura_worker.transcribe import GroqWhisper

    audio = tmp_path / "a.m4a"
    audio.write_bytes(b"audio")

    with pytest.raises(RuntimeError, match="429"):
        GroqWhisper("k", session=FakeSession(FakeResponse(429, {}))).transcribe(audio)


def test_groq_skips_files_over_its_limit(tmp_path):
    from kura_worker.transcribe import GroqWhisper

    audio = tmp_path / "big.m4a"
    audio.write_bytes(b"x" * 11)
    session = FakeSession(FakeResponse(200, {"text": "x"}))

    with pytest.raises(RuntimeError, match="too large"):
        GroqWhisper("k", session=session, max_bytes=10).transcribe(audio)
    assert session.calls == []


class Named:
    def __init__(self, engine, error=None):
        self.engine = engine
        self.error = error
        self.calls = 0

    def transcribe(self, audio):
        from kura_worker.extract.video import Transcript

        self.calls += 1
        if self.error:
            raise self.error
        return Transcript(text="t", language="es", engine=self.engine)


def test_the_fallback_uses_the_next_transcriber_when_one_fails(tmp_path):
    from kura_worker.transcribe import FallbackTranscriber

    groq, local = Named("groq", RuntimeError("down")), Named("local")

    assert (
        FallbackTranscriber([groq, local]).transcribe(tmp_path / "a").engine == "local"
    )
    assert (groq.calls, local.calls) == (1, 1)


def test_the_fallback_raises_the_last_error_when_all_fail(tmp_path):
    from kura_worker.transcribe import FallbackTranscriber

    chain = FallbackTranscriber(
        [Named("groq", RuntimeError("a")), Named("local", RuntimeError("b"))]
    )

    with pytest.raises(RuntimeError, match="b"):
        chain.transcribe(tmp_path / "a")


def test_falls_back_to_the_cpu_when_the_gpu_model_cannot_load(tmp_path):
    made = []

    def factory(name, device, compute, root):
        made.append(device)
        if device == "cuda":
            raise ValueError("float16 is not supported on this device")
        return FakeModel(device)

    whisper = LocalWhisper(tmp_path / "models", factory=factory, has_gpu=lambda: True)

    assert whisper.transcribe(tmp_path / "a.m4a").text == "hola mundo"
    whisper.transcribe(tmp_path / "b.m4a")
    assert made == ["cuda", "cpu"]  # the GPU is not tried again


class FlakyGpuModel(FakeModel):
    """Works once on the GPU, then runs out of memory."""

    def __init__(self, device):
        super().__init__(device)
        self.runs = 0

    def transcribe(self, path, **options):
        self.runs += 1
        if self.device == "cuda" and self.runs > 1:
            raise RuntimeError("CUDA failed with error out of memory")
        return super().transcribe(path, **options)


def test_moves_to_the_cpu_when_the_gpu_fails_after_working(tmp_path):
    made = []

    def factory(name, device, compute, root):
        made.append(device)
        return FlakyGpuModel(device)

    whisper = LocalWhisper(tmp_path / "models", factory=factory, has_gpu=lambda: True)

    whisper.transcribe(tmp_path / "a.m4a")
    assert whisper.transcribe(tmp_path / "b.m4a").text == "hola mundo"
    assert made == ["cuda", "cpu"]


def test_bad_audio_on_the_gpu_is_raised_and_keeps_the_gpu(tmp_path):
    made = []

    def factory(name, device, compute, root):
        made.append(device)
        return FakeModel(
            device, RuntimeError("Invalid data found when processing input")
        )

    whisper = LocalWhisper(tmp_path / "models", factory=factory, has_gpu=lambda: True)

    with pytest.raises(RuntimeError, match="Invalid data"):
        whisper.transcribe(tmp_path / "a.m4a")
    with pytest.raises(RuntimeError, match="Invalid data"):
        whisper.transcribe(tmp_path / "b.m4a")
    assert made == ["cuda"]


def test_transcription_is_light_on_the_cpu(tmp_path):
    models = []

    def factory(name, device, compute, root):
        models.append(FakeModel(device))
        return models[-1]

    LocalWhisper(tmp_path / "m", factory=factory, has_gpu=lambda: False).transcribe(
        tmp_path / "a.m4a"
    )

    # Greedy decoding and voice detection: much less work for nearly the same text.
    assert models[0].options["beam_size"] == 1
    assert models[0].options["vad_filter"] is True


def test_the_cpu_model_uses_half_the_cores(monkeypatch):
    import sys
    import types

    seen = {}

    class Whisper:
        def __init__(self, model, **options):
            seen.update(options)

    monkeypatch.setitem(
        sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Whisper)
    )
    monkeypatch.setattr("os.cpu_count", lambda: 8)
    from kura_worker.transcribe import _whisper

    _whisper("small", "cpu", "int8", "root")

    assert seen["cpu_threads"] == 4
