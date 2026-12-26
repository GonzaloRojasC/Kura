from datetime import UTC, datetime

import pytest

from kura_worker.errors import PermanentJobError
from kura_worker.extract.fetch import FetchedPage
from kura_worker.extract.web import extract_web_page

from .fakes import FakeFetcher, html_page

URL = "https://blog.example.com/enlaces"


def test_an_article_gives_its_text_as_markdown_and_its_metadata():
    fetcher = FakeFetcher({URL: html_page(URL, "article.html")})

    result = extract_web_page(URL, fetcher)

    assert result.title == "Cómo organizar tus enlaces guardados"
    assert result.author == "Lucía Fernández"
    assert result.published_at == datetime(2026, 3, 14, tzinfo=UTC)
    assert result.thumbnail_url == "https://blog.example.com/images/enlaces.jpg"
    assert result.language == "es"
    assert result.metadata == {
        "site_name": "Blog de Ejemplo",
        "description": "Una guía práctica para no perder nunca más un enlace útil.",
        "final_url": URL,
    }
    assert "## Guardar no es lo mismo que recordar" in result.content_md
    assert "revisar los enlaces de la semana cada domingo" in result.content_md
    # Navigation, related links and the footer are left out.
    assert "Artículos relacionados" not in result.content_md
    assert "Todos los derechos reservados" not in result.content_md


def test_a_page_with_only_preview_tags_keeps_its_description_as_content():
    url = "https://www.instagram.com/p/abc123/"
    fetcher = FakeFetcher({url: html_page(url, "social_post.html")})

    result = extract_web_page(url, fetcher)

    # The Instagram wrapper becomes caption plus author.
    assert (result.title, result.author) == ("Arroz que no se pega", "Chef Ana")
    assert result.content_md == (
        "El truco es lavar el arroz tres veces y no destapar la olla. #cocina #arroz"
    )
    assert result.thumbnail_url == "https://cdn.example.com/p/arroz.jpg"
    assert result.metadata["site_name"] == "Instagram"


def test_the_final_url_after_redirects_is_kept():
    final = "https://blog.example.com/2026/enlaces"
    fetcher = FakeFetcher({URL: html_page(final, "article.html")})

    assert extract_web_page(URL, fetcher).metadata["final_url"] == final


def test_a_page_without_readable_content_fails_for_good():
    page = FetchedPage(URL, "text/html", b"<html><body><div></div></body></html>")

    with pytest.raises(PermanentJobError, match="could not find readable content"):
        extract_web_page(URL, FakeFetcher({URL: page}))


def test_a_link_that_is_not_a_web_page_fails_for_good():
    page = FetchedPage(URL, "application/pdf", b"%PDF-1.7")

    with pytest.raises(PermanentJobError, match="application/pdf"):
        extract_web_page(URL, FakeFetcher({URL: page}))


def test_very_long_content_is_cut_and_marked():
    # Distinct paragraphs: trafilatura drops repeated ones.
    paragraphs = "".join(
        f"<p>Paragraph {i}: " + "word " * 100 + "</p>" for i in range(200)
    )
    body = (
        "<html><head><title>Long</title></head>"
        f"<body><article>{paragraphs}</article></body></html>"
    )
    page = FetchedPage(URL, "text/html", body.encode())

    result = extract_web_page(URL, FakeFetcher({URL: page}), max_chars=10_000)

    assert len(result.content_md) <= 10_000
    assert result.metadata["truncated"] is True
