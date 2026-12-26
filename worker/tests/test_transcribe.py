from types import SimpleNamespace

import pytest

from kura_worker.transcribe import LocalWhisper


class FakeModel:
    def __init__(self, device, error=None):
        self.device = device
        self.error = error

    def transcribe(self, path, vad_filter):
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
