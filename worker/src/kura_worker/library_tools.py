"""What the chat model may do with the library: search, read, organize.

Every change goes through the store, so it gets a revision and the phone
syncs it. Nothing here deletes links or spaces. Results are kept short: each
one goes back to the model as tokens.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .embeddings import VectorIndex
from .store import INBOX, SpaceCycleError, Store

MAX_NAME = 60
SEARCH_LIMIT = 8
MAX_LINKS_PER_CALL = 50
TEXT_CHARS = 6000
SUMMARY_CHARS = 300


class ToolError(ValueError):
    """Bad input from the model; its message goes back to the model."""


class LibraryTools:
    def __init__(self, store: Store, vectors: VectorIndex | None) -> None:
        self._store = store
        self._vectors = vectors
        # What changed, for the person reading the chat.
        self.actions: list[dict[str, Any]] = []
        # Links the tools showed the model, by id: the only ones it may cite.
        self.seen: dict[str, dict[str, Any]] = {}

    # -- reading ------------------------------------------------------------

    def search(
        self, query: str, space: str | None = None, limit: int = SEARCH_LIMIT
    ) -> list[dict[str, Any]]:
        space_id = self._space_filter(space)
        limit = min(max(int(limit), 1), 20)
        if not query.strip():
            # No words: the newest links, of one space when given.
            found = self._store.list_items(None, limit, space_id)
        elif self._vectors is not None:
            found = self._vectors.search(query, limit, space_id)
        else:
            found = self._store.list_items(query, limit, space_id)
        names = self._space_names()
        for item in found[:limit]:
            self._see(item)
        return [self._brief(item, names) for item in found[:limit]]

    def get_link(self, link_id: str) -> dict[str, Any]:
        item = self._store.get_item(link_id)
        if item is None:
            raise ToolError(f"no link with id {link_id}")
        self._see(item)
        names = self._space_names()
        text = self._store.get_content(link_id) or ""
        return {
            **self._brief(item, names),
            "url": item.get("canonical_url") or item.get("url"),
            "summary": item.get("summary"),
            "key_points": item.get("key_points") or [],
            "text": text[:TEXT_CHARS],
        }

    def list_spaces(self) -> dict[str, Any]:
        listed = self._store.list_spaces()
        names = {s["id"]: s["name"] for s in listed["spaces"]}
        return {
            "spaces": [
                {
                    "id": s["id"],
                    "name": s["name"],
                    "links": s["item_count"],
                    "parent": names.get(s["parent_id"]),
                }
                for s in listed["spaces"]
            ],
            "inbox": listed["inbox_count"],
            "all": listed["all_count"],
        }

    # -- changes ------------------------------------------------------------

    def create_space(self, name: str, parent: str | None = None) -> dict[str, Any]:
        name = _name(name)
        found = self._space(parent) if parent else None  # an unknown parent is an error
        if existing := self._find_space(name):
            if found is None:
                return existing
            # Already there: put it inside the parent asked for.
            moved = self.move_space(existing["id"], found["id"])
            return {**existing, "parent": moved["parent"]}
        space, _ = self._store.create_space(
            name, parent_id=found["id"] if found else None
        )
        action = {"type": "space_created", "space": space["name"]}
        if found:
            action["parent"] = found["name"]
        self.actions.append(action)
        return {
            "id": space["id"],
            "name": space["name"],
            "parent": found["name"] if found else None,
        }

    def move_space(self, space: str, parent: str | None) -> dict[str, Any]:
        """Puts `space` inside `parent`, or at the top level with no parent."""
        found = self._space(space)
        target = self._space(parent) if parent else None
        try:
            self._store.move_space(found["id"], target["id"] if target else None)
        except SpaceCycleError as error:
            raise ToolError(
                f"{found['name']} cannot go inside itself or its own subspaces"
            ) from error
        self.actions.append(
            {
                "type": "space_moved",
                "space": found["name"],
                "to": target["name"] if target else None,
            }
        )
        return {"id": found["id"], "parent": target["name"] if target else None}

    def rename_space(self, space: str, name: str) -> dict[str, Any]:
        found = self._space(space)
        name = _name(name)
        renamed = self._store.rename_space(found["id"], name)
        if renamed["name"] != found["name"]:
            self.actions.append(
                {
                    "type": "space_renamed",
                    "space": renamed["name"],
                    "from": found["name"],
                }
            )
        return {"id": renamed["id"], "name": renamed["name"]}

    def add_to_space(self, link_ids: Sequence[str], space: str) -> dict[str, Any]:
        found = self._space(space)
        count = self._change(link_ids, found, "add")
        if count:
            self.actions.append(
                {"type": "links_added", "space": found["name"], "count": count}
            )
        return {"space": found["name"], "added": count}

    def remove_from_space(self, link_ids: Sequence[str], space: str) -> dict[str, Any]:
        found = self._space(space)
        count = self._change(link_ids, found, "remove")
        if count:
            self.actions.append(
                {"type": "links_removed", "space": found["name"], "count": count}
            )
        return {"space": found["name"], "removed": count}

    # -- helpers ------------------------------------------------------------

    def _change(self, link_ids: Sequence[str], space: dict[str, Any], op: str) -> int:
        ids = list(dict.fromkeys(i for i in link_ids if isinstance(i, str)))
        if not ids:
            raise ToolError("no link ids given")
        if len(ids) > MAX_LINKS_PER_CALL:
            raise ToolError(f"at most {MAX_LINKS_PER_CALL} links per call")
        items = {i: self._store.get_item(i) for i in ids}
        missing = [i for i, item in items.items() if item is None]
        if missing:
            raise ToolError(f"no links with ids {', '.join(missing)}")
        changed = 0
        for link_id, item in items.items():
            inside = space["id"] in item["space_ids"]
            if (op == "add") == inside:
                continue
            if self._store.change_membership(link_id, space["id"], op) is None:
                changed += 1
        return changed

    def _spaces(self) -> list[dict[str, Any]]:
        return self._store.list_spaces()["spaces"]

    def _space_names(self) -> dict[str, str]:
        return {s["id"]: s["name"] for s in self._spaces()}

    def _find_space(self, ref: str) -> dict[str, Any] | None:
        ref = ref.strip()
        for s in self._spaces():
            if s["id"] == ref or s["name"].casefold() == ref.casefold():
                return {"id": s["id"], "name": s["name"]}
        return None

    def _space(self, ref: str) -> dict[str, Any]:
        found = self._find_space(ref or "")
        if found is None:
            raise ToolError(f"no space named {ref!r}; call list_spaces")
        return found

    def sources(self, ids: Sequence[str]) -> list[dict[str, Any]]:
        """The seen links among `ids`, once each, in the order given."""
        listed = dict.fromkeys(i for i in ids if i in self.seen)
        return [self.seen[i] for i in listed]

    def named_in(self, text: str, limit: int = 8) -> list[dict[str, Any]]:
        """Seen links whose title the text names, in the order it names them."""
        lowered = text.casefold()
        found = []
        for link in self.seen.values():
            title = (link["title"] or "").strip().casefold()
            at = lowered.find(title) if len(title) >= 8 else -1
            if at >= 0:
                found.append((at, link))
        return [link for _, link in sorted(found, key=lambda pair: pair[0])][:limit]

    def _see(self, item: dict[str, Any]) -> None:
        self.seen[item["id"]] = {
            "id": item["id"],
            "title": item.get("title") or item.get("url"),
            "url": item.get("canonical_url") or item.get("url"),
            "source": item.get("source"),
        }

    def _space_filter(self, space: str | None) -> str | None:
        if not space:
            return None
        if space.strip().casefold() == INBOX:
            return INBOX
        return self._space(space)["id"]

    @staticmethod
    def _brief(item: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
        summary = item.get("summary") or ""
        return {
            "id": item["id"],
            "title": item.get("title") or item.get("url"),
            "source": item.get("source"),
            "tags": item.get("tags") or [],
            "spaces": [names[s] for s in item.get("space_ids") or [] if s in names],
            "summary": summary[:SUMMARY_CHARS],
            "saved_at": item.get("created_at"),
        }


def _name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name:
        raise ToolError("the space name is empty")
    if len(name) > MAX_NAME:
        raise ToolError(f"space names have at most {MAX_NAME} characters")
    return name
