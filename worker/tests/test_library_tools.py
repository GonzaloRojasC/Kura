import pytest

from kura_worker.library_tools import LibraryTools, ToolError

from .test_embeddings import processed


@pytest.fixture
def lib(store):
    return LibraryTools(store, None)


def test_search_finds_links_with_their_spaces(store, lib):
    found = processed(store, "https://a.dev/pandas", "Pandas para principiantes")
    processed(store, "https://a.dev/otro", "Cocina fácil")
    space = lib.create_space("Datos")["id"]
    lib.add_to_space([found], "datos")

    [hit] = lib.search("pandas")

    assert hit["id"] == found
    assert hit["title"] == "Pandas para principiantes"
    assert hit["spaces"] == ["Datos"]
    assert lib.search("pandas", space=space)[0]["id"] == found
    assert lib.search("pandas", space="inbox") == []


def test_create_space_reuses_one_with_the_same_name(store, lib):
    first = lib.create_space("  Recetas ")
    again = lib.create_space("recetas")

    assert first["id"] == again["id"]
    assert first["name"] == "Recetas"
    assert [a["type"] for a in lib.actions] == ["space_created"]
    assert store.list_spaces()["spaces"][0]["name"] == "Recetas"


def test_add_and_remove_links_by_space_name_or_id(store, lib):
    a = processed(store, "https://a.dev/a", "A")
    b = processed(store, "https://a.dev/b", "B")
    space = lib.create_space("Leer")["id"]
    rev = store.get_item(a)["rev"]

    assert lib.add_to_space([a, b], "Leer") == {"space": "Leer", "added": 2}
    assert store.get_item(a)["space_ids"] == [space]
    assert store.get_item(a)["rev"] > rev  # the phone syncs it
    assert lib.remove_from_space([b], space) == {"space": "Leer", "removed": 1}
    assert store.get_item(b)["space_ids"] == []
    assert lib.actions[-2:] == [
        {"type": "links_added", "space": "Leer", "count": 2},
        {"type": "links_removed", "space": "Leer", "count": 1},
    ]


def test_rename_space(store, lib):
    space = lib.create_space("Viejo")["id"]

    assert lib.rename_space("viejo", "Nuevo")["name"] == "Nuevo"
    assert store.list_spaces()["spaces"][0]["name"] == "Nuevo"
    assert lib.actions[-1] == {
        "type": "space_renamed",
        "space": "Nuevo",
        "from": "Viejo",
    }
    assert space


def test_list_spaces_counts_links(store, lib):
    a = processed(store, "https://a.dev/a", "A")
    processed(store, "https://a.dev/b", "B")
    lib.create_space("Uno")
    lib.add_to_space([a], "Uno")

    listed = lib.list_spaces()

    assert listed["spaces"] == [
        {"id": listed["spaces"][0]["id"], "name": "Uno", "links": 1, "parent": None}
    ]
    assert listed["inbox"] == 1


def test_get_link_returns_its_text_cut_short(store, lib):
    item = processed(store, "https://a.dev/a", "A")
    with store.write() as conn:
        conn.execute(
            "update items set content_md = ? where id = ?", ("x" * 20_000, item)
        )

    link = lib.get_link(item)

    assert link["title"] == "A"
    assert len(link["text"]) == 6000


@pytest.mark.parametrize(
    "call",
    [
        lambda lib: lib.add_to_space(["nope"], "Uno"),
        lambda lib: lib.add_to_space([], "Uno"),
        lambda lib: lib.add_to_space(["x"], "No existe"),
        lambda lib: lib.get_link("nope"),
        lambda lib: lib.create_space(""),
        lambda lib: lib.create_space("x" * 61),
        lambda lib: lib.rename_space("No existe", "Otro"),
    ],
)
def test_bad_input_is_a_tool_error(store, lib, call):
    lib.create_space("Uno")

    with pytest.raises(ToolError):
        call(lib)


def test_an_empty_query_lists_the_newest_links_of_a_space(store):
    lib = LibraryTools(store, None)
    space = lib.create_space("Herramientas")
    link = processed(store, "https://a.dev/tool", "Una herramienta")
    lib.add_to_space([link], "Herramientas")

    found = lib.search("", space=space["id"])

    assert [f["id"] for f in found] == [link]


def test_spaces_can_be_made_inside_others_and_moved(store):
    lib = LibraryTools(store, None)
    cocina = lib.create_space("Cocina")

    postres = lib.create_space("Postres", parent="Cocina")
    dulces = lib.create_space("Dulces")
    lib.move_space("Dulces", "Cocina")

    listed = {s["name"]: s for s in lib.list_spaces()["spaces"]}
    assert postres["parent"] == "Cocina"
    assert listed["Postres"]["parent"] == "Cocina"
    assert listed["Dulces"]["parent"] == "Cocina"
    assert listed["Cocina"]["parent"] is None
    assert lib.actions[-1] == {"type": "space_moved", "space": "Dulces", "to": "Cocina"}
    with pytest.raises(ToolError):
        lib.move_space("Cocina", "Dulces")  # inside its own subspace
    assert dulces["id"] != cocina["id"]


def test_creating_an_existing_space_inside_a_parent_moves_it_there(store):
    lib = LibraryTools(store, None)
    lib.create_space("Cocina")
    lib.create_space("Postres")

    again = lib.create_space("Postres", parent="Cocina")

    listed = {s["name"]: s for s in lib.list_spaces()["spaces"]}
    assert listed["Postres"]["parent"] == "Cocina"
    assert again["parent"] == "Cocina"
    assert lib.actions[-1] == {
        "type": "space_moved",
        "space": "Postres",
        "to": "Cocina",
    }
    with pytest.raises(ToolError):
        lib.create_space("Postres", parent="No existe")
