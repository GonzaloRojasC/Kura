"""One pass over links saved before social titles were cleaned up."""

from __future__ import annotations

import logging

from .extract.social import clean_title
from .store import Store

log = logging.getLogger(__name__)

DONE_KEY = "titles_v1"


class TitleBackfill:
    def __init__(self, store: Store) -> None:
        self._store = store

    def run_once(self) -> int:
        """Returns how many titles changed; does nothing after the first pass."""
        if self._store.get_meta(DONE_KEY):
            return 0
        changed = 0
        with self._store.write() as conn:
            rows = conn.execute(
                "select id, title, author, source from items where title is not null"
            ).fetchall()
            for row in rows:
                title, author = clean_title(row["title"], row["author"], row["source"])
                if (title, author) == (row["title"], row["author"]):
                    continue
                conn.execute(
                    "update items set title = ?, author = ?, updated_at = ?, rev = ?"
                    " where id = ?",
                    (
                        title,
                        author,
                        self._store.now(),
                        self._store.next_rev(conn),
                        row["id"],
                    ),
                )
                self._store.reindex(conn, row["id"])
                changed += 1
        self._store.set_meta(DONE_KEY, "1")
        log.info("Cleaned %d social titles", changed)
        return changed
