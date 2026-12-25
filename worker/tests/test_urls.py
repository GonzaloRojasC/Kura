import pytest

from kura_worker.urls import MAX_URL_LENGTH, InvalidUrlError, normalize_url


def canonical(url: str) -> str:
    return normalize_url(url).canonical_url


def test_removes_utm_parameters():
    url = "https://blog.example.com/post?utm_source=x&utm_medium=social&utm_campaign=launch"

    assert canonical(url) == "https://blog.example.com/post"


def test_removes_the_youtube_si_share_parameter():
    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=AbCdEf123"

    assert canonical(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_removes_instagram_igsh_and_igshid_parameters():
    assert (
        canonical("https://www.instagram.com/reel/C1abc/?igsh=MWQ1ZGUx")
        == "https://www.instagram.com/p/C1abc/"
    )
    assert (
        canonical("https://www.instagram.com/p/C2xyz/?igshid=ZmY2")
        == "https://www.instagram.com/p/C2xyz/"
    )


def test_removes_the_facebook_fbclid_parameter():
    assert (
        canonical("https://example.com/article?id=7&fbclid=IwAR0abc")
        == "https://example.com/article?id=7"
    )


def test_keeps_parameters_that_identify_the_content():
    assert (
        canonical("https://example.com/search?q=dbt&page=2&utm_source=x")
        == "https://example.com/search?q=dbt&page=2"
    )


def test_an_untouched_query_is_left_as_written():
    assert (
        canonical("https://example.com/a?b=c%20d&e")
        == "https://example.com/a?b=c%20d&e"
    )


def test_a_bare_host_gets_a_root_path_and_a_lowercase_name():
    assert canonical("HTTPS://Example.COM") == "https://example.com/"


def test_default_ports_are_dropped():
    assert canonical("https://example.com:443/a") == "https://example.com/a"
    assert canonical("http://example.com:80/a") == "http://example.com/a"
    assert canonical("https://example.com:8443/a") == "https://example.com:8443/a"


def test_expands_youtu_be_short_links_to_the_watch_url():
    assert (
        canonical("https://youtu.be/dQw4w9WgXcQ?si=AbCdEf123")
        == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )


def test_youtu_be_drops_other_parameters_after_the_video_id():
    # The same video at another start time is the same content.
    assert (
        canonical("https://youtu.be/dQw4w9WgXcQ?t=42")
        == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )


def test_unifies_m_youtube_com_with_www_youtube_com():
    assert (
        canonical("https://m.youtube.com/watch?v=dQw4w9WgXcQ")
        == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )


def test_unifies_youtube_com_without_www():
    assert (
        canonical("https://youtube.com/watch?v=dQw4w9WgXcQ")
        == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )


@pytest.mark.parametrize("url", ["https://youtu.be/", "https://youtu.be"])
def test_rejects_a_youtu_be_link_without_a_video_id(url):
    with pytest.raises(InvalidUrlError):
        normalize_url(url)


def test_leaves_other_youtube_subdomains_alone():
    result = normalize_url("https://music.youtube.com/watch?v=abc&si=x")

    assert result.canonical_url == "https://music.youtube.com/watch?v=abc"
    assert result.source == "youtube"


def test_every_share_variant_of_one_video_maps_to_the_same_canonical_url():
    variants = [
        "https://youtu.be/dQw4w9WgXcQ?si=one",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ&si=two",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&utm_source=share",
    ]

    assert {canonical(url) for url in variants} == {
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    }


@pytest.mark.parametrize(
    ("url", "source"),
    [
        ("https://www.youtube.com/watch?v=abc", "youtube"),
        ("https://youtu.be/abc", "youtube"),
        ("https://www.tiktok.com/@user/video/123", "tiktok"),
        ("https://vm.tiktok.com/ZMabc/", "tiktok"),
        ("https://www.instagram.com/reel/abc/", "instagram"),
        ("https://www.facebook.com/watch?v=123", "facebook"),
        ("https://fb.watch/abc/", "facebook"),
        ("https://x.com/user/status/123", "x"),
        ("https://twitter.com/user/status/123", "x"),
        ("https://www.linkedin.com/posts/user_activity-123", "linkedin"),
        ("https://es.pinterest.com/pin/123/", "pinterest"),
        ("https://pin.it/abc", "pinterest"),
        ("https://www.pinterest.com.mx/pin/1/", "pinterest"),
        ("https://medium.com/@user/some-post", "article"),
    ],
)
def test_detects_the_source(url, source):
    assert normalize_url(url).source == source


def test_does_not_mistake_look_alike_domains_for_known_sources():
    assert normalize_url("https://notyoutube.com/watch?v=abc").source == "article"


def test_trims_surrounding_whitespace():
    assert canonical("  https://example.com/a  ") == "https://example.com/a"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "not a url",
        "ftp://example.com/file",
        "javascript:alert(1)",
        "https://",
        "https://exa mple.com/",
        "https://example.com/a\x00b",
        "https://example.com/a\x07b",
        "https://example.com/\ud800",
        "https://user:secret@example.com/x",
    ],
)
def test_rejects_what_is_not_a_plain_http_url(url):
    with pytest.raises(InvalidUrlError):
        normalize_url(url)


def test_rejects_urls_longer_than_2048_characters():
    base = "https://example.com/"

    assert MAX_URL_LENGTH == 2048
    normalize_url(base + "a" * (2048 - len(base)))
    with pytest.raises(InvalidUrlError):
        normalize_url(base + "a" * (2049 - len(base)))


# -- same content on one platform is one canonical URL (phase 7, S4) ---------


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s&list=PL1",
        "https://www.youtube.com/watch?feature=share&v=dQw4w9WgXcQ",
        "https://youtube.com/shorts/dQw4w9WgXcQ?si=x",
        "https://m.youtube.com/shorts/dQw4w9WgXcQ",
        "https://www.youtube.com/live/dQw4w9WgXcQ",
        "https://www.youtube.com/embed/dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ?t=3",
    ],
)
def test_every_youtube_link_to_one_video_is_the_same(url):
    assert canonical(url) == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def test_youtube_pages_that_are_not_a_video_keep_their_path():
    assert canonical("https://www.youtube.com/@channel/videos") == (
        "https://www.youtube.com/@channel/videos"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/p/C1abc/",
        "https://instagram.com/reel/C1abc/?igsh=x",
        "https://www.instagram.com/reels/C1abc",
        "https://www.instagram.com/tv/C1abc/?utm_source=ig",
        "https://www.instagram.com/someone/reel/C1abc/",
    ],
)
def test_every_instagram_link_to_one_post_is_the_same(url):
    assert canonical(url) == "https://www.instagram.com/p/C1abc/"


def test_instagram_profiles_keep_their_path():
    assert canonical("https://www.instagram.com/someone/") == (
        "https://www.instagram.com/someone/"
    )


def test_tiktok_video_links_drop_their_query():
    assert canonical(
        "https://www.tiktok.com/@user/video/7300000000000000000?is_from_webapp=1&sender_device=pc"
    ) == "https://www.tiktok.com/@user/video/7300000000000000000"
    assert canonical("https://m.tiktok.com/@user/video/7300000000000000000") == (
        "https://www.tiktok.com/@user/video/7300000000000000000"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com/user/status/1700000000000000000",
        "https://twitter.com/user/status/1700000000000000000?s=20",
        "https://mobile.twitter.com/someone_else/status/1700000000000000000",
        "https://x.com/i/web/status/1700000000000000000",
    ],
)
def test_every_x_link_to_one_post_is_the_same(url):
    assert canonical(url) == "https://x.com/i/status/1700000000000000000"


def test_short_links_that_need_a_redirect_stay_as_they_are():
    assert canonical("https://vm.tiktok.com/ZMabc/") == "https://vm.tiktok.com/ZMabc/"


def test_the_same_content_on_two_platforms_stays_two_links():
    assert canonical("https://www.youtube.com/shorts/abc123") != canonical(
        "https://www.tiktok.com/@user/video/123"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://www.instagram.com/reels/audio/1234567890/",
        "https://www.youtube.com/embed/videoseries?list=PL123",
        "https://www.youtube.com/embed/live_stream?channel=UC123",
    ],
)
def test_pages_that_only_look_like_one_piece_of_content_keep_their_url(url):
    assert canonical(url) == url


def test_two_instagram_audio_pages_stay_apart():
    assert canonical("https://www.instagram.com/reels/audio/111/") != canonical(
        "https://www.instagram.com/reels/audio/222/"
    )
