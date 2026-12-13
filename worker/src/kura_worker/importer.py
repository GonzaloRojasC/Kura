"""Copies the library from the old Supabase database into SQLite."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from .store import Store

COLUMNS = (
    "id, url, canonical_url, source, status, last_error, captured_from, title, author,"
    " published_at, thumbnail_url, content_md, summary, key_points, tags, content_type,"
    " language, metadata, created_at, updated_at, processed_at"
)


@dataclass(frozen=True)
class ImportResult:
    imported: int
    skipped: int


def fetch_supabase_rows(database_url: str) -> Iterator[dict[str, Any]]:
    """Reads every item of the old database, oldest first."""
    import psycopg
    from psycopg.rows import dict_row

    with (
        psycopg.connect(database_url, row_factory=dict_row, connect_timeout=10) as conn,
        conn.cursor(name="kura_import") as cursor,
    ):
        cursor.execute(f"select {COLUMNS} from public.items order by created_at")
        yield from cursor


def import_supabase(store: Store, rows: Iterable[dict[str, Any]]) -> ImportResult:
    """Adds the items that are not here yet; running it again adds nothing."""
    imported = skipped = 0
    for row in rows:
        if store.import_item(row):
            imported += 1
        else:
            skipped += 1
    return ImportResult(imported, skipped)
