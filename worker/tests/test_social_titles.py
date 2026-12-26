import pytest

from kura_worker.extract.social import clean_title
from kura_worker.title_backfill import TitleBackfill

from .test_embeddings import processed
from .test_thumb_backfill import set_row


@pytest.mark.parametrize(
    ("title", "author", "source", "expected"),
    [
        (
            'Felipe Salinas en Instagram: "Clone any voice from a short clip in real time, without an account. Link in bio"',
            None,
            "instagram",
            (
                "Clone any voice from a short clip in real time, without an account.",
                "Felipe Salinas",
            ),
        ),
        (
            "Ana on Instagram: “Recetas fáciles 🍝”",
            None,
            "instagram",
            ("Recetas fáciles 🍝", "Ana"),
        ),
        (
            "7 mill. reproducciones · 21 mil reacciones | Para founders, agencias y pymes que quieren usar agentes de IA. Más texto",
            None,
            "facebook",
            ("Para founders, agencias y pymes que quieren usar agentes de IA.", None),
        ),
        (
            "1.2K views · 30 reactions | Short clip",
            "Page",
            "facebook",
            ("Short clip", "Page"),
        ),
        # Other sources keep their titles, even ones that look like a wrapper.
        ("10 views on design | Blog", None, "web", ("10 views on design | Blog", None)),
        ('Ana en Instagram: "Hola"', None, "web", ('Ana en Instagram: "Hola"', None)),
        ("A normal article title", "Lucía", "web", ("A normal article title", "Lucía")),
        (None, None, "facebook", (None, None)),
    ],
)
def test_clean_title(title, author, source, expected):
    assert clean_title(title, author, source) == expected


def test_a_long_caption_is_cut_at_a_word():
    caption = "palabra " * 40
    title, _ = clean_title(f'Ana en Instagram: "{caption}"', None, "instagram")

    assert len(title) <= 91
    assert title.endswith("…")
    assert not title.endswith(" …")


def test_saved_social_titles_are_fixed_once(store):
    post = processed(store, "https://www.instagram.com/p/abc/", "x")
    set_row(
        store,
        post,
        title='Felipe Salinas en Instagram: "Clone any voice. More"',
        source="instagram",
    )
    article = processed(store, "https://a.dev/post", "A normal article title")
    rev = store.get_item(article)["rev"]

    assert TitleBackfill(store).run_once() == 1
    assert TitleBackfill(store).run_once() == 0

    fixed = store.get_item(post)
    assert (fixed["title"], fixed["author"]) == ("Clone any voice.", "Felipe Salinas")
    assert store.get_item(article)["rev"] == rev
    # The search index follows the new title.
    assert [i["id"] for i in store.list_items("clone")] == [post]
