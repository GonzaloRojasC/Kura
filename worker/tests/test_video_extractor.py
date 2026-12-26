from pathlib import Path

import pytest

from kura_worker.errors import SourceUnavailableError
from kura_worker.extract.video import (
    MAX_SECONDS,
    TooLongError,
    Transcript,
    VideoInfo,
    extract_video_post,
)

from .fakes import FakeFetcher, html_page

REEL = "https://www.facebook.com/reel/123"


class FakeDownloader:
    """Writes a fake audio file into the folder it is given, like yt-dlp."""

    def __init__(self, info: VideoInfo | None = None, error: Exception | None = None):
        self.info = info
        self.error = error
        self.folders: list[Path] = []

    def download(self, url: str, folder: Path) -> VideoInfo:
        self.folders.append(folder)
        if self.error:
            raise self.error
        audio = folder / "123.m4a"
        audio.write_bytes(b"audio")
        return VideoInfo(audio=audio, **self.info)


class FakeTranscriber:
    def __init__(self, text: str = "hola a todos", error: Exception | None = None):
        self.text = text
        self.error = error
        self.paths: list[Path] = []

    def transcribe(self, audio: Path) -> Transcript:
        self.paths.append(audio)
        assert audio.exists()
        if self.error:
            raise self.error
        return Transcript(text=self.text, language="es", engine="local")


INFO = {
    "title": "Deja de Ver Tutoriales. Empieza a Construir Agentes de IA.",
    "author": "Skool",
    "description": "Para founders y pymes.",
    "thumbnail": "https://scontent.example/cover.jpg",
    "duration": 45.0,
}


def test_a_video_post_gets_its_real_title_and_what_is_said_in_it():
    downloader, transcriber = FakeDownloader(INFO), FakeTranscriber()

    result = extract_video_post(REEL, FakeFetcher({}), downloader, transcriber)

    assert result.title == INFO["title"]
    assert result.author == "Skool"
    assert result.thumbnail_url == INFO["thumbnail"]
    assert result.language == "es"
    assert "Para founders y pymes." in result.content_md
    assert "hola a todos" in result.content_md
    assert result.metadata["transcript"] == "local"
    assert result.metadata["duration"] == 45.0


def test_the_audio_is_deleted_after_transcribing():
    downloader, transcriber = FakeDownloader(INFO), FakeTranscriber()

    extract_video_post(REEL, FakeFetcher({}), downloader, transcriber)

    [folder] = downloader.folders
    assert transcriber.paths == [folder / "123.m4a"]
    assert not folder.exists()


def test_the_audio_is_deleted_when_transcribing_fails():
    downloader = FakeDownloader(INFO)
    transcriber = FakeTranscriber(error=RuntimeError("model crashed"))

    result = extract_video_post(REEL, FakeFetcher({}), downloader, transcriber)

    assert not downloader.folders[0].exists()
    # A failed transcription keeps the post text; the job does not fail.
    assert result.content_md == "Para founders y pymes."
    assert result.metadata["transcript"] == "failed"


def test_a_post_that_cannot_be_downloaded_keeps_its_preview_tags():
    downloader = FakeDownloader(error=RuntimeError("login required"))
    fetcher = FakeFetcher({REEL: html_page(REEL, "social_post.html")})

    result = extract_video_post(REEL, fetcher, downloader, FakeTranscriber())

    assert result.metadata["site_name"] == "Instagram"
    assert result.metadata["transcript"] == "none"
    assert not downloader.folders[0].exists()


def test_a_long_video_is_not_transcribed_but_keeps_its_details():
    downloader = FakeDownloader(error=TooLongError(INFO, MAX_SECONDS + 1))
    transcriber = FakeTranscriber()

    result = extract_video_post(REEL, FakeFetcher({}), downloader, transcriber)

    assert result.title == INFO["title"]
    assert result.content_md == "Para founders y pymes."
    assert result.metadata["transcript"] == "too_long"
    assert transcriber.paths == []


def test_an_unavailable_post_that_cannot_be_read_either_stays_unavailable():
    downloader = FakeDownloader(error=RuntimeError("removed"))

    class Gone(FakeFetcher):
        def get(self, url, accept=""):
            raise SourceUnavailableError("gone")

    with pytest.raises(SourceUnavailableError):
        extract_video_post(REEL, Gone({}), downloader, FakeTranscriber())


class FakeYdl:
    def __init__(self, info):
        self.info = info
        self.downloaded = False

    def __call__(self, options):
        self.options = options
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download):
        assert download is False
        return self.info

    def process_ie_result(self, info, download):
        self.downloaded = True
        folder = Path(self.options["outtmpl"]).parent
        (folder / "123.m4a").write_bytes(b"audio")
        return info


def test_yt_dlp_downloads_the_audio_with_the_post_details(tmp_path):
    from kura_worker.extract.video import YtDlpDownloader

    ydl = FakeYdl(
        {
            "title": "Un reel",
            "uploader": "Ana",
            "description": " texto ",
            "duration": 30,
        }
    )

    info = YtDlpDownloader(ydl).download(REEL, tmp_path)

    assert info.audio == tmp_path / "123.m4a"
    assert (info.title, info.author, info.description, info.duration) == (
        "Un reel",
        "Ana",
        "texto",
        30,
    )
    assert ydl.options["noplaylist"] is True


def test_yt_dlp_refuses_long_videos_before_downloading(tmp_path):
    from kura_worker.extract.video import YtDlpDownloader

    ydl = FakeYdl({"title": "Una charla", "duration": MAX_SECONDS + 60})

    with pytest.raises(TooLongError) as caught:
        YtDlpDownloader(ydl).download(REEL, tmp_path)

    assert caught.value.details["title"] == "Una charla"
    assert ydl.downloaded is False


def test_yt_dlp_measures_the_audio_when_the_duration_is_unknown(tmp_path):
    from kura_worker.extract.video import YtDlpDownloader

    ydl = FakeYdl({"title": "Sin duración"})
    downloader = YtDlpDownloader(ydl, measure=lambda path: MAX_SECONDS + 1)

    with pytest.raises(TooLongError) as caught:
        downloader.download(REEL, tmp_path)

    assert caught.value.details["title"] == "Sin duración"
    assert caught.value.details["duration"] == MAX_SECONDS + 1


def test_yt_dlp_keeps_short_audio_with_an_unknown_duration(tmp_path):
    from kura_worker.extract.video import YtDlpDownloader

    info = YtDlpDownloader(
        FakeYdl({"title": "Corto"}), measure=lambda path: 40.0
    ).download(REEL, tmp_path)

    assert info.duration == 40.0


@pytest.mark.parametrize(
    "info",
    [
        {"title": "En vivo", "is_live": True},
        {"title": "Pronto", "live_status": "is_upcoming"},
        {"title": "Lista", "_type": "playlist", "entries": []},
    ],
)
def test_yt_dlp_refuses_live_streams_and_lists_before_downloading(tmp_path, info):
    from kura_worker.extract.video import NotAVideoError, YtDlpDownloader

    ydl = FakeYdl(info)

    with pytest.raises(NotAVideoError):
        YtDlpDownloader(ydl).download(REEL, tmp_path)
    assert ydl.downloaded is False


def test_only_the_start_of_a_long_video_is_transcribed():
    from kura_worker.extract.video import TRANSCRIBE_SECONDS

    downloader = FakeDownloader({**INFO, "duration": 3 * 3600})
    transcriber = FakeTranscriber()
    trims = []

    def trim(source, target, seconds):
        trims.append((source.name, seconds))
        target.write_bytes(b"part")
        return target

    result = extract_video_post(
        REEL, FakeFetcher({}), downloader, transcriber, trim=trim
    )

    assert trims == [("123.m4a", TRANSCRIBE_SECONDS)]
    assert transcriber.paths[0].name != "123.m4a"
    assert result.metadata["transcribed_seconds"] == TRANSCRIBE_SECONDS
    assert not downloader.folders[0].exists()


def test_a_short_video_is_transcribed_whole():
    downloader = FakeDownloader(INFO)
    trims = []

    result = extract_video_post(
        REEL,
        FakeFetcher({}),
        downloader,
        FakeTranscriber(),
        trim=lambda *a: trims.append(a),
    )

    assert trims == []
    assert "transcribed_seconds" not in result.metadata


def test_trimming_real_audio_keeps_only_the_start(tmp_path):
    import math
    import wave

    import av

    from kura_worker.extract.video import _audio_seconds, trim_audio

    source = tmp_path / "long.wav"
    with wave.open(str(source), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        frames = bytearray()
        for n in range(8000 * 5):
            frames += int(8000 * math.sin(n / 10)).to_bytes(2, "little", signed=True)
        out.writeframes(bytes(frames))

    part = trim_audio(source, tmp_path / "part.wav", 2)

    assert abs(_audio_seconds(part) - 2) < 0.1
    assert av.open(str(part)).streams.audio[0].rate == 16000
