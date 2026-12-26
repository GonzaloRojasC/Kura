"""The PC's library: one SQLite file with items, jobs, worker status and tombstones.

Thread model: one connection shared by every thread (the API's threadpool, the
worker loop, its heartbeat), guarded by one re-entrant lock. SQLite allows a
single writer anyway and every operation here is short, so this is simpler and
safer than a connection per thread. Reads take the lock too.

Revision: `meta.rev` is a global counter. Every insert, update or delete of an
item takes the next value and stamps the row (a delete stamps its tombstone), so
a client that kept the last `rev` it saw can ask for everything newer.

Spaces: a space change takes the next global `rev`, a membership change bumps the
item's. A deleted space leaves a tombstone and its id is never used again. An
item's `space_ids` are in the order they were added; with none it is in the Inbox.

Devices: each paired phone has its own token; only its SHA-256 is kept. Unpairing
marks the row revoked instead of deleting it, so an old token is never imported
again. Device changes do not touch `rev`.
"""

import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .urls import InvalidUrlError, is_short_link, names_one_item, normalize_url

Clock = Callable[[], datetime]

CHAT_TITLE = 60  # characters of the first question kept as a chat's name

SCHEMA = """
create table if not exists items (
  id text primary key,
  url text not null,
  canonical_url text not null unique,
  source text not null,
  status text not null default 'pending'
    check (status in ('pending', 'processing', 'done', 'failed')),
  last_error text,
  captured_from text not null,
  title text,
  author text,
  published_at text,
  thumbnail_url text,
  summary text,
  key_points text not null default '[]',
  tags text not null default '[]',
  content_type text,
  language text,
  metadata text not null default '{}',
  content_md text,
  created_at text not null,
  updated_at text not null,
  processed_at text,
  rev integer not null
);
create index if not exists items_rev_idx on items (rev);
create index if not exists items_created_at_idx on items (created_at desc);

create table if not exists jobs (
  id integer primary key autoincrement,
  item_id text not null references items (id) on delete cascade,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'done', 'failed')),
  priority integer not null default 0,
  attempts integer not null default 0,
  max_attempts integer not null default 5,
  available_at text not null,
  locked_by text,
  locked_at text,
  last_error text,
  created_at text not null,
  updated_at text not null
);
create index if not exists jobs_claim_idx on jobs (status, priority desc, available_at);
create index if not exists jobs_item_idx on jobs (item_id);

create table if not exists worker_status (
  worker_id text primary key,
  version text not null,
  started_at text not null,
  last_seen_at text not null,
  current_job_id integer
);

create table if not exists tombstones (
  id text primary key,
  rev integer not null
);
create index if not exists tombstones_rev_idx on tombstones (rev);

create table if not exists spaces (
  id text primary key,
  name text not null,
  created_at text not null,
  updated_at text not null,
  rev integer not null,
  parent_id text
);
create index if not exists spaces_rev_idx on spaces (rev);

create table if not exists item_spaces (
  item_id text not null references items (id) on delete cascade,
  space_id text not null references spaces (id) on delete cascade,
  added_at text not null,
  primary key (item_id, space_id)
);
create index if not exists item_spaces_space_idx on item_spaces (space_id);

create table if not exists space_tombstones (
  id text primary key,
  rev integer not null
);
create index if not exists space_tombstones_rev_idx on space_tombstones (rev);

create table if not exists item_vectors (
  item_id text primary key,
  digest text not null,
  vector blob not null
);

create table if not exists tag_aliases (
  alias text primary key,
  canonical text not null
);

create table if not exists tag_suggestions (
  tag text not null,
  candidate text not null,
  score real not null,
  dismissed integer not null default 0,
  primary key (tag, candidate)
);

create table if not exists token_log (
  id integer primary key,
  at text not null,
  kind text not null,
  item_id text,
  provider text,
  input_tokens integer,
  output_tokens integer
);

create table if not exists chats (
  id text primary key,
  title text not null,
  created_at text not null,
  updated_at text not null
);

create table if not exists chat_messages (
  id integer primary key,
  chat_id text not null references chats(id) on delete cascade,
  role text not null,
  content text not null,
  actions text not null default '[]',
  sources text not null default '[]',
  created_at text not null
);
create index if not exists chat_messages_chat_idx on chat_messages (chat_id, id);

create table if not exists meta (key text primary key, value text not null);
insert or ignore into meta (key, value) values ('rev', '0');

create table if not exists devices (
  id text primary key,
  name text not null,
  token_hash text not null unique,
  created_at text not null,
  last_seen_at text,
  revoked_at text
);

-- At most one row: a new code replaces the previous one, redeeming deletes it.
-- `key` goes only into the QR, so the PC can prove itself before it gets the code.
create table if not exists pairing_codes (
  code text primary key,
  expires_at text not null,
  key text
);

create virtual table if not exists items_fts using fts5(
  item_id unindexed, title, summary, tags, content_md,
  tokenize = 'unicode61 remove_diacritics 2'
);
"""

SPACE_COLUMNS = "id, name, created_at, updated_at, rev, parent_id"

# The `space` filter's value for items that belong to no space.
INBOX = "inbox"

# Everything an Item carries besides `space_ids`; `content_md` stays out of lists and sync.
ITEM_COLUMNS = (
    "id, url, canonical_url, source, status, last_error, captured_from, title, "
    "author, published_at, thumbnail_url, summary, key_points, tags, content_type, "
    "language, metadata, created_at, updated_at, processed_at, rev"
)

MAX_LIMIT = 500

# Bumped when the canonical URL rules change; opening an older library re-applies them.
CANONICAL_VERSION = "3"
TRANSCRIBE_KEY = "transcribe_videos"
PAIRING_LIFETIME = timedelta(minutes=5)

log = logging.getLogger(__name__)

# What a client may know about a link before the worker processes it.
PREVIEW_COLUMNS = ("title", "author", "thumbnail_url")


class ItemNotFoundError(LookupError):
    pass


class NotFailedError(Exception):
    """Only a failed item can be retried."""


def _newly_followed(url: str, saved_source: str, source: str) -> bool:
    """A share link of a platform that the canonical rules before v3 did not follow."""
    if source != saved_source:
        return True  # lnkd.in or t.co, saved as an article
    path = urlsplit(url).path
    return source in ("instagram", "facebook") and path.startswith("/share/")


class SpaceNotFoundError(LookupError):
    pass


class SpaceCycleError(ValueError):
    """A space cannot go inside itself or one of its own subspaces."""


class SpaceDeletedError(Exception):
    """A deleted space's id is never used again."""


@dataclass(frozen=True)
class CaptureResult:
    item: dict[str, Any]
    duplicate: bool


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    """ISO 8601 UTC with fixed width, so the strings sort like the moments."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def clean(value):
    """NUL characters break text search and some clients; drop them."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


def item_from_row(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    for key in ("key_points", "tags", "metadata"):
        item[key] = json.loads(item[key])
    item["space_ids"] = _space_ids(conn, item["id"])
    return item


def _space_ids(conn: sqlite3.Connection, item_id: str) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            "select space_id from item_spaces where item_id = ?"
            " order by added_at, rowid",
            (item_id,),
        )
    ]


class Store:
    def __init__(self, path: Path | str, clock: Clock = utc_now) -> None:
        self.clock = clock
        self._lock = threading.RLock()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(
            path, isolation_level=None, check_same_thread=False, timeout=30
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("pragma journal_mode = wal")
        self._conn.execute("pragma synchronous = normal")
        self._conn.execute("pragma foreign_keys = on")
        self._conn.executescript(SCHEMA)
        self._add_pairing_key_column()
        self._add_space_parent_column()
        self._conn.execute(
            "insert or ignore into meta (key, value) values ('pc_id', ?)",
            (uuid.uuid4().hex,),
        )
        self._recanonicalize(path)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def now(self) -> str:
        return iso(self.clock())

    def _add_space_parent_column(self) -> None:
        """For libraries whose spaces predate subspaces: all stay at the top."""
        with self.write() as conn:
            columns = conn.execute("pragma table_info(spaces)").fetchall()
            if "parent_id" not in {column["name"] for column in columns}:
                conn.execute("alter table spaces add column parent_id text")

    def _add_pairing_key_column(self) -> None:
        """For libraries whose pairing table predates the QR's key."""
        with self.write() as conn:
            columns = conn.execute("pragma table_info(pairing_codes)").fetchall()
            if "key" not in {column["name"] for column in columns}:
                conn.execute("alter table pairing_codes add column key text")

    def _recanonicalize(self, path: Path | str) -> None:
        """Re-applies the current canonical URL rules to every saved item.

        Items that now share a canonical URL are the same content: the older one
        stays, gets the other's spaces, and the other leaves a tombstone. The
        database is copied next to itself first, because this rewrites rows.
        """
        with self.read() as conn:
            row = conn.execute(
                "select value from meta where key = 'canonical_version'"
            ).fetchone()
            if row is not None and row[0] == CANONICAL_VERSION:
                return
            rows = conn.execute(
                "select id, url, canonical_url, source from items"
                " order by created_at, id"
            ).fetchall()
        changes = []
        sources = []
        unresolved = []
        for item in rows:
            try:
                normalized = normalize_url(item["url"])
            except InvalidUrlError:
                continue
            if is_short_link(item["url"]):
                # Its canonical URL came from following the link; recomputing it
                # from the link would undo that. Share links the older rules did
                # not know (lnkd.in, instagram.com/share) are processed again to
                # reach their post; generic shorteners (bit.ly, pin.it) stay done.
                if not names_one_item(item["canonical_url"]) and _newly_followed(
                    item["url"], item["source"], normalized.source
                ):
                    unresolved.append(item["id"])
                    if normalized.source != item["source"]:
                        sources.append((item["id"], normalized.source))
                continue
            if normalized.canonical_url != item["canonical_url"]:
                changes.append((item["id"], normalized.canonical_url))
        if (changes or sources or unresolved) and str(path) != ":memory:":
            stamp = self.clock().strftime("%Y%m%d-%H%M%S")
            backup = sqlite3.connect(
                f"{path}.before-canonical-v{CANONICAL_VERSION}-{stamp}"
            )
            with self._lock:
                self._conn.backup(backup)
            backup.close()
        with self.write() as conn:
            for item_id, canonical in changes:
                other = conn.execute(
                    "select id from items where canonical_url = ? and id != ?",
                    (canonical, item_id),
                ).fetchone()
                if other is not None:
                    # Rows come oldest first, so an item already holding the URL is
                    # newer unless it was itself just moved there; keep the older one.
                    keep, drop = sorted(
                        (item_id, other["id"]),
                        key=lambda i: conn.execute(
                            "select created_at, id from items where id = ?", (i,)
                        ).fetchone()[:],
                    )
                    self.merge_into(conn, keep, drop)
                    if keep != item_id:
                        continue
                conn.execute(
                    "update items set canonical_url = ?, updated_at = ?, rev = ? where id = ?",
                    (canonical, self.now(), self.next_rev(conn), item_id),
                )
            for item_id, source in sources:
                conn.execute(
                    "update items set source = ?, updated_at = ?, rev = ? where id = ?",
                    (source, self.now(), self.next_rev(conn), item_id),
                )
            for item_id in unresolved:
                conn.execute(
                    "update items set status = 'pending', last_error = null,"
                    " updated_at = ?, rev = ? where id = ?",
                    (self.now(), self.next_rev(conn), item_id),
                )
                conn.execute(
                    "update jobs set status = 'queued', attempts = 0, available_at = ?,"
                    " locked_by = null, locked_at = null, last_error = null,"
                    " updated_at = ? where item_id = ?",
                    (self.now(), self.now(), item_id),
                )
            if changes or unresolved:
                log.info(
                    "Applied the canonical URL rules to %s saved links; %s share"
                    " links go back to the queue",
                    len(changes),
                    len(unresolved),
                )
            conn.execute(
                "insert or replace into meta (key, value) values ('canonical_version', ?)",
                (CANONICAL_VERSION,),
            )

    def merge_into(self, conn: sqlite3.Connection, keep_id: str, drop_id: str) -> None:
        """`drop_id` is the same content as `keep_id`: its spaces move over and it
        is deleted with a tombstone (its job goes with it)."""
        conn.execute(
            "insert or ignore into item_spaces (item_id, space_id, added_at)"
            " select ?, space_id, added_at from item_spaces where item_id = ?",
            (keep_id, drop_id),
        )
        rev = self.next_rev(conn)
        conn.execute("delete from items where id = ?", (drop_id,))
        conn.execute("delete from items_fts where item_id = ?", (drop_id,))
        conn.execute(
            "insert or replace into tombstones (id, rev) values (?, ?)", (drop_id, rev)
        )
        self._touch_item(conn, keep_id)

    # -- plumbing -----------------------------------------------------------

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """One atomic write transaction; rolls back on any exception."""
        with self._lock:
            self._conn.execute("begin immediate")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("rollback")
                raise
            self._conn.execute("commit")

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn

    @staticmethod
    def next_rev(conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "update meta set value = cast(value as integer) + 1 where key = 'rev'"
            " returning cast(value as integer)"
        ).fetchone()
        return row[0]

    def get_meta(self, key: str) -> str | None:
        with self.read() as conn:
            row = conn.execute(
                "select value from meta where key = ?", (key,)
            ).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.write() as conn:
            conn.execute(
                "insert or replace into meta (key, value) values (?, ?)", (key, value)
            )

    def queue_state(self) -> dict[str, Any]:
        """Links the PC still has to process, and until when the queue is paused."""
        with self.read() as conn:
            waiting = conn.execute(
                "select count(*) from jobs where status in ('queued', 'running')"
            ).fetchone()[0]
            paused = conn.execute(
                "select value from meta where key = 'queue_paused_until'"
            ).fetchone()
        until = paused[0] if paused and paused[0] > self.now() else None
        return {"waiting": waiting, "paused_until": until}

    def transcribe_videos(self) -> bool:
        """Whether video posts are downloaded and transcribed; on unless switched off."""
        return self.get_meta(TRANSCRIBE_KEY) != "0"

    def set_transcribe_videos(self, on: bool) -> None:
        self.set_meta(TRANSCRIBE_KEY, "1" if on else "0")

    def tag_counts(self) -> list[tuple[str, int]]:
        """Every tag in use and on how many links, most used first."""
        with self.read() as conn:
            rows = conn.execute(
                "select t.value, count(*) as n from items, json_each(items.tags) t"
                " group by t.value order by n desc, t.value"
            ).fetchall()
        return [(row[0], row[1]) for row in rows]

    def tag_aliases(self) -> dict[str, str]:
        with self.read() as conn:
            return dict(conn.execute("select alias, canonical from tag_aliases"))

    def add_tag_alias(self, alias: str, canonical: str) -> None:
        with self.write() as conn:
            self._alias(conn, alias, canonical)

    @staticmethod
    def _alias(conn: sqlite3.Connection, alias: str, canonical: str) -> None:
        conn.execute(
            "update tag_aliases set canonical = ? where canonical = ?",
            (canonical, alias),
        )
        conn.execute(
            "insert or replace into tag_aliases (alias, canonical) values (?, ?)",
            (alias, canonical),
        )

    def rename_tag(self, old: str, new: str) -> int:
        """Replaces `old` with `new` on every link (phones get it on the next
        sync) and remembers `old` as an alias. Returns how many links changed."""
        with self.write() as conn:
            rows = conn.execute(
                "select id, tags from items where exists"
                " (select 1 from json_each(items.tags) t where t.value = ?)",
                (old,),
            ).fetchall()
            now = self.now()
            for row in rows:
                tags = [new if tag == old else tag for tag in json.loads(row["tags"])]
                unique = list(dict.fromkeys(tags))
                conn.execute(
                    "update items set tags = ?, updated_at = ?, rev = ? where id = ?",
                    (json.dumps(unique), now, self.next_rev(conn), row["id"]),
                )
                self.reindex(conn, row["id"])
            self._alias(conn, old, new)
            conn.execute(
                "delete from tag_suggestions where tag = ? or candidate = ?", (old, old)
            )
            return len(rows)

    def suggest_tag(self, tag: str, candidate: str, score: float) -> None:
        """Offers to merge `tag` into `candidate`, unless already offered or refused."""
        with self.write() as conn:
            conn.execute(
                "insert or ignore into tag_suggestions (tag, candidate, score)"
                " values (?, ?, ?)",
                (tag, candidate, score),
            )

    def dismiss_tag_suggestion(self, tag: str, candidate: str) -> None:
        with self.write() as conn:
            conn.execute(
                "insert into tag_suggestions (tag, candidate, score, dismissed)"
                " values (?, ?, 0, 1) on conflict (tag, candidate)"
                " do update set dismissed = 1",
                (tag, candidate),
            )

    def tag_suggestions(self) -> list[dict[str, Any]]:
        counts = dict(self.tag_counts())
        with self.read() as conn:
            rows = conn.execute(
                "select tag, candidate, score from tag_suggestions"
                " where dismissed = 0 order by score desc, tag"
            ).fetchall()
        return [
            {
                "tag": row["tag"],
                "candidate": row["candidate"],
                "score": row["score"],
                "tag_count": counts.get(row["tag"], 0),
                "candidate_count": counts.get(row["candidate"], 0),
            }
            for row in rows
        ]

    def log_tokens(
        self,
        conn: sqlite3.Connection,
        kind: str,
        *,
        item_id: str | None = None,
        provider: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
    ) -> None:
        """Records one model call (a summary or an agent answer) and what it cost."""
        conn.execute(
            "insert into token_log (at, kind, item_id, provider, input_tokens, output_tokens)"
            " values (?, ?, ?, ?, ?, ?)",
            (self.now(), kind, item_id, provider, input_tokens, output_tokens),
        )

    # -- chat history -------------------------------------------------------

    def save_chat_turn(
        self,
        chat_id: str,
        question: str,
        answer: str,
        actions: list[dict[str, Any]],
        sources: list[dict[str, Any]],
    ) -> None:
        """Appends one question and its answer; the first question names the chat."""
        stamp = self.now()
        title = question if len(question) <= CHAT_TITLE else question[:CHAT_TITLE] + "…"
        with self.write() as conn:
            conn.execute(
                "insert into chats (id, title, created_at, updated_at) values (?, ?, ?, ?)"
                " on conflict(id) do update set updated_at = excluded.updated_at",
                (chat_id, title, stamp, stamp),
            )
            conn.executemany(
                "insert into chat_messages (chat_id, role, content, actions, sources,"
                " created_at) values (?, ?, ?, ?, ?, ?)",
                [
                    (chat_id, "user", question, "[]", "[]", stamp),
                    (
                        chat_id,
                        "assistant",
                        answer,
                        json.dumps(actions, ensure_ascii=False),
                        json.dumps(sources, ensure_ascii=False),
                        stamp,
                    ),
                ],
            )

    def list_chats(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.read() as conn:
            rows = conn.execute(
                "select c.id, c.title, c.created_at, c.updated_at,"
                " (select count(*) from chat_messages m where m.chat_id = c.id)"
                " as messages from chats c order by c.updated_at desc, c.rowid desc"
                " limit ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_chat(self, chat_id: str) -> dict[str, Any] | None:
        with self.read() as conn:
            chat = conn.execute(
                "select id, title, created_at, updated_at from chats where id = ?",
                (chat_id,),
            ).fetchone()
            if chat is None:
                return None
            rows = conn.execute(
                "select role, content, actions, sources, created_at from chat_messages"
                " where chat_id = ? order by id",
                (chat_id,),
            ).fetchall()
        messages = [
            {
                **dict(row),
                "actions": json.loads(row["actions"]),
                "sources": json.loads(row["sources"]),
            }
            for row in rows
        ]
        return {"chat": dict(chat), "messages": messages}

    def delete_chat(self, chat_id: str) -> bool:
        with self.write() as conn:
            conn.execute("delete from chat_messages where chat_id = ?", (chat_id,))
            return (
                conn.execute("delete from chats where id = ?", (chat_id,)).rowcount > 0
            )

    def token_usage(self) -> dict[str, dict[str, int]]:
        """Calls and tokens per kind; calls with no reported count add zero tokens."""
        with self.read() as conn:
            rows = conn.execute(
                "select kind, count(*), coalesce(sum(input_tokens), 0),"
                " coalesce(sum(output_tokens), 0) from token_log group by kind"
            ).fetchall()
        return {
            kind: {"calls": calls, "input_tokens": sent, "output_tokens": received}
            for kind, calls, sent, received in rows
        }

    def token_log(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.read() as conn:
            rows = conn.execute(
                "select at, kind, item_id, provider, input_tokens, output_tokens"
                " from token_log order by id desc limit ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def reindex(conn: sqlite3.Connection, item_id: str) -> None:
        conn.execute("delete from items_fts where item_id = ?", (item_id,))
        row = conn.execute(
            "select title, summary, tags, content_md from items where id = ?",
            (item_id,),
        ).fetchone()
        if row is not None:
            tags = " ".join(json.loads(row["tags"]))
            conn.execute(
                "insert into items_fts (item_id, title, summary, tags, content_md)"
                " values (?, ?, ?, ?, ?)",
                (item_id, row["title"], row["summary"], tags, row["content_md"]),
            )

    # -- revision, items ----------------------------------------------------

    @property
    def rev(self) -> int:
        with self.read() as conn:
            return int(
                conn.execute("select value from meta where key = 'rev'").fetchone()[0]
            )

    def capture(
        self,
        url: str,
        captured_from: str,
        *,
        item_id: str | None = None,
        created_at: datetime | None = None,
        preview: dict[str, str | None] | None = None,
        space_ids: list[str] | None = None,
    ) -> CaptureResult:
        """Saves a link and queues its job, or returns the item already saved.

        Raises InvalidUrlError. An item is the same when it has the canonical URL
        or the id the client chose, so replaying a capture is harmless. A preview
        only fills what is still empty on an item that has not been processed.
        `space_ids` are added to the item's; unknown or deleted ones are dropped.
        """
        normalized = normalize_url(url)
        with self.write() as conn:
            existing = conn.execute(
                f"select {ITEM_COLUMNS} from items where canonical_url = ? or id = ?",
                (normalized.canonical_url, item_id),
            ).fetchone()
            if existing is not None:
                self._fill_preview(conn, existing["id"], preview)
                if self._add_spaces(conn, existing["id"], space_ids or []):
                    self._touch_item(conn, existing["id"])
                return CaptureResult(self._item(conn, existing["id"]), True)
            new_id = item_id or str(uuid.uuid4())
            now = self.now()
            stamp = iso(created_at) if created_at else now
            rev = self.next_rev(conn)
            conn.execute(
                "insert into items (id, url, canonical_url, source, captured_from,"
                " created_at, updated_at, rev) values (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    new_id,
                    url.strip(),
                    normalized.canonical_url,
                    normalized.source,
                    captured_from,
                    stamp,
                    now,
                    rev,
                ),
            )
            conn.execute("delete from tombstones where id = ?", (new_id,))
            self._fill_preview(conn, new_id, preview, rev=rev)
            self._add_spaces(conn, new_id, space_ids or [])
            self.reindex(conn, new_id)
            self.enqueue(conn, new_id)
            return CaptureResult(self._item(conn, new_id), False)

    def _fill_preview(
        self,
        conn: sqlite3.Connection,
        item_id: str,
        preview: dict[str, str | None] | None,
        *,
        rev: int | None = None,
    ) -> None:
        """Sets the empty preview columns of an unprocessed item.

        `rev` is the one already taken for a new item; otherwise the change takes
        the next one, and nothing changes when there is nothing to fill.
        """
        row = conn.execute(
            "select title, author, thumbnail_url, processed_at from items where id = ?",
            (item_id,),
        ).fetchone()
        if row["processed_at"] is not None:
            return
        filled = {
            name: value
            for name in PREVIEW_COLUMNS
            if (value := clean((preview or {}).get(name))) and not row[name]
        }
        if not filled:
            return
        assignments = ", ".join(f"{name} = ?" for name in filled)
        conn.execute(
            f"update items set {assignments}, updated_at = ?, rev = ? where id = ?",
            (*filled.values(), self.now(), rev or self.next_rev(conn), item_id),
        )
        self.reindex(conn, item_id)

    def enqueue(self, conn: sqlite3.Connection, item_id: str) -> None:
        now = self.now()
        conn.execute(
            "insert into jobs (item_id, available_at, created_at, updated_at)"
            " values (?, ?, ?, ?)",
            (item_id, now, now, now),
        )

    def _add_spaces(
        self, conn: sqlite3.Connection, item_id: str, space_ids: list[str]
    ) -> bool:
        """Adds the item to the spaces that exist; True if any was new."""
        now = self.now()
        added = 0
        for space_id in space_ids:
            added += conn.execute(
                "insert or ignore into item_spaces (item_id, space_id, added_at)"
                " select ?, id, ? from spaces where id = ?",
                (item_id, now, space_id),
            ).rowcount
        return added > 0

    def _touch_item(self, conn: sqlite3.Connection, item_id: str) -> None:
        conn.execute(
            "update items set updated_at = ?, rev = ? where id = ?",
            (self.now(), self.next_rev(conn), item_id),
        )

    @staticmethod
    def _item(conn: sqlite3.Connection, item_id: str) -> dict[str, Any]:
        row = conn.execute(
            f"select {ITEM_COLUMNS} from items where id = ?", (item_id,)
        ).fetchone()
        return item_from_row(conn, row)

    def get_item(self, item_id: str) -> dict[str, Any] | None:
        with self.read() as conn:
            row = conn.execute(
                f"select {ITEM_COLUMNS} from items where id = ?", (item_id,)
            ).fetchone()
            return item_from_row(conn, row) if row else None

    def get_content(self, item_id: str) -> str | None:
        with self.read() as conn:
            row = conn.execute(
                "select content_md from items where id = ?", (item_id,)
            ).fetchone()
            return row[0] if row else None

    def list_items(
        self, q: str | None = None, limit: int = 100, space: str | None = None
    ) -> list[dict[str, Any]]:
        """Newest first, or best match for `q`; `space` is a space id or INBOX."""
        limit = min(max(limit, 1), MAX_LIMIT)
        terms = re.findall(r"\w+", q or "")
        with self.read() as conn:
            if q is not None and q.strip():
                if not terms:
                    return []
                match = " ".join(f'"{term}"*' for term in terms)
                where, params = _in_space("i", space)
                rows = conn.execute(
                    f"select {_prefixed('i')} from items_fts f join items i on i.id = f.item_id"
                    f" where items_fts match ? and {where}"
                    " order by bm25(items_fts, 0.0, 10.0, 5.0, 8.0, 1.0), i.created_at desc"
                    " limit ?",
                    (match, *params, limit),
                ).fetchall()
            else:
                where, params = _in_space("items", space)
                rows = conn.execute(
                    f"select {ITEM_COLUMNS} from items where {where}"
                    " order by created_at desc, id limit ?",
                    (*params, limit),
                ).fetchall()
            return [item_from_row(conn, row) for row in rows]

    def delete_item(self, item_id: str) -> bool:
        """Deletes the item and its job, leaving a tombstone. False if unknown."""
        with self.write() as conn:
            if (
                conn.execute("select 1 from items where id = ?", (item_id,)).fetchone()
                is None
            ):
                return False
            rev = self.next_rev(conn)
            conn.execute("delete from items where id = ?", (item_id,))
            conn.execute("delete from items_fts where item_id = ?", (item_id,))
            conn.execute(
                "insert or replace into tombstones (id, rev) values (?, ?)",
                (item_id, rev),
            )
            return True

    def retry_item(self, item_id: str) -> dict[str, Any]:
        """Sends a failed item back to the queue with a fresh set of attempts."""
        with self.write() as conn:
            row = conn.execute(
                "select status from items where id = ?", (item_id,)
            ).fetchone()
            if row is None:
                raise ItemNotFoundError(item_id)
            if row["status"] != "failed":
                raise NotFailedError(item_id)
            now = self.now()
            conn.execute(
                "update items set status = 'pending', last_error = null,"
                " updated_at = ?, rev = ? where id = ?",
                (now, self.next_rev(conn), item_id),
            )
            reset = conn.execute(
                "update jobs set status = 'queued', attempts = 0, available_at = ?,"
                " locked_by = null, locked_at = null, last_error = null, updated_at = ?"
                " where item_id = ?",
                (now, now, item_id),
            )
            if reset.rowcount == 0:
                self.enqueue(conn, item_id)
            return self._item(conn, item_id)

    def is_tombstoned(self, item_id: str) -> bool:
        with self.read() as conn:
            return (
                conn.execute(
                    "select 1 from tombstones where id = ?", (item_id,)
                ).fetchone()
                is not None
            )

    def changes_since(
        self, since: int, *, content: bool = False
    ) -> tuple[int, list[dict[str, Any]], list[dict[str, Any]]]:
        """The current rev, items changed after `since`, and ids deleted after it.

        `content` adds each item's full text (`content_md`).
        """
        columns = f"{ITEM_COLUMNS}, content_md" if content else ITEM_COLUMNS
        with self.read() as conn:
            rev = self.rev
            items = [
                item_from_row(conn, r)
                for r in conn.execute(
                    f"select {columns} from items where rev > ? order by rev",
                    (since,),
                )
            ]
            deleted = [
                {"id": r["id"], "rev": r["rev"]}
                for r in conn.execute(
                    "select id, rev from tombstones where rev > ? order by rev",
                    (since,),
                )
            ]
            return rev, items, deleted

    # -- spaces and memberships ---------------------------------------------

    def create_space(
        self, name: str, space_id: str | None = None, parent_id: str | None = None
    ) -> tuple[dict[str, Any], bool]:
        """The space and whether it is new; an existing id is returned unchanged.

        A parent that is not there (deleted meanwhile) makes a top-level space.
        Raises SpaceDeletedError.
        """
        space_id = space_id or str(uuid.uuid4())
        with self.write() as conn:
            if self._space_tombstoned(conn, space_id):
                raise SpaceDeletedError(space_id)
            existing = self._space(conn, space_id)
            if existing is not None:
                return existing, False
            if parent_id is not None and self._space(conn, parent_id) is None:
                parent_id = None
            now = self.now()
            conn.execute(
                "insert into spaces (id, name, created_at, updated_at, rev, parent_id)"
                " values (?, ?, ?, ?, ?, ?)",
                (space_id, clean(name), now, now, self.next_rev(conn), parent_id),
            )
            return self._space(conn, space_id), True

    def move_space(self, space_id: str, parent_id: str | None) -> dict[str, Any]:
        """Puts the space inside `parent_id`, or at the top with None.

        Raises SpaceNotFoundError (the space or the parent), SpaceDeletedError
        or SpaceCycleError.
        """
        with self.write() as conn:
            space = self._space(conn, space_id)
            if space is None:
                if self._space_tombstoned(conn, space_id):
                    raise SpaceDeletedError(space_id)
                raise SpaceNotFoundError(space_id)
            if parent_id is not None:
                if self._space(conn, parent_id) is None:
                    raise SpaceNotFoundError(parent_id)
                # Walk up from the new parent: meeting the space itself is a cycle.
                ancestor: str | None = parent_id
                while ancestor is not None:
                    if ancestor == space_id:
                        raise SpaceCycleError(space_id)
                    row = self._space(conn, ancestor)
                    ancestor = row["parent_id"] if row else None
            if space["parent_id"] == parent_id:
                return space
            conn.execute(
                "update spaces set parent_id = ?, updated_at = ?, rev = ? where id = ?",
                (parent_id, self.now(), self.next_rev(conn), space_id),
            )
            return self._space(conn, space_id)

    def rename_space(self, space_id: str, name: str | None) -> dict[str, Any]:
        """Renames the space; with no name it only checks that it is there.

        Raises SpaceNotFoundError or SpaceDeletedError.
        """
        with self.write() as conn:
            space = self._space(conn, space_id)
            if space is None:
                if self._space_tombstoned(conn, space_id):
                    raise SpaceDeletedError(space_id)
                raise SpaceNotFoundError(space_id)
            if name is None or clean(name) == space["name"]:
                return space
            conn.execute(
                "update spaces set name = ?, updated_at = ?, rev = ? where id = ?",
                (clean(name), self.now(), self.next_rev(conn), space_id),
            )
            return self._space(conn, space_id)

    def delete_space(self, space_id: str) -> bool:
        """Deletes the space, never its items. False if unknown."""
        with self.write() as conn:
            if self._space(conn, space_id) is None:
                return False
            members = conn.execute(
                "select item_id from item_spaces where space_id = ?", (space_id,)
            ).fetchall()
            conn.execute("delete from item_spaces where space_id = ?", (space_id,))
            for member in members:
                self._touch_item(conn, member["item_id"])
            # Its subspaces move up one level; each change reaches the phone.
            parent = self._space(conn, space_id)["parent_id"]
            children = conn.execute(
                "select id from spaces where parent_id = ?", (space_id,)
            ).fetchall()
            for child in children:
                conn.execute(
                    "update spaces set parent_id = ?, updated_at = ?, rev = ?"
                    " where id = ?",
                    (parent, self.now(), self.next_rev(conn), child["id"]),
                )
            conn.execute("delete from spaces where id = ?", (space_id,))
            conn.execute(
                "insert into space_tombstones (id, rev) values (?, ?)",
                (space_id, self.next_rev(conn)),
            )
            return True

    def is_space_tombstoned(self, space_id: str) -> bool:
        with self.read() as conn:
            return self._space_tombstoned(conn, space_id)

    def list_spaces(self) -> dict[str, Any]:
        """Every space with its item count, plus the Inbox and All counts."""
        with self.read() as conn:
            spaces = [
                dict(row)
                for row in conn.execute(
                    f"select {SPACE_COLUMNS}, (select count(*) from item_spaces m"
                    " where m.space_id = spaces.id) as item_count from spaces"
                )
            ]
            where, params = _in_space("items", INBOX)
            inbox = conn.execute(
                f"select count(*) from items where {where}", params
            ).fetchone()[0]
            total = conn.execute("select count(*) from items").fetchone()[0]
        spaces.sort(key=lambda s: (s["name"].casefold(), s["created_at"], s["id"]))
        return {"spaces": spaces, "inbox_count": inbox, "all_count": total}

    def set_item_spaces(self, item_id: str, space_ids: list[str]) -> dict[str, Any]:
        """Replaces the item's spaces; unknown or deleted ids are dropped.

        Raises ItemNotFoundError.
        """
        with self.write() as conn:
            if not conn.execute(
                "select 1 from items where id = ?", (item_id,)
            ).fetchone():
                raise ItemNotFoundError(item_id)
            removed = [s for s in _space_ids(conn, item_id) if s not in space_ids]
            for space_id in removed:
                self._remove_space(conn, item_id, space_id)
            if self._add_spaces(conn, item_id, space_ids) or removed:
                self._touch_item(conn, item_id)
            return self._item(conn, item_id)

    def change_membership(
        self, item_id: str, space_id: str, op: str, *, apply: bool = True
    ) -> str | None:
        """Adds or removes one space of an item; the error code if it cannot.

        Without `apply` it only says whether it could. Removing from a space that
        is gone has nothing left to do, so it is not an error.
        """
        with self.write() as conn:
            if not conn.execute(
                "select 1 from items where id = ?", (item_id,)
            ).fetchone():
                return "not_found"
            if op == "add" and self._space(conn, space_id) is None:
                if self._space_tombstoned(conn, space_id):
                    return "space_deleted"
                return "not_found"
            if apply:
                if op == "add":
                    changed = self._add_spaces(conn, item_id, [space_id])
                else:
                    changed = self._remove_space(conn, item_id, space_id)
                if changed:
                    self._touch_item(conn, item_id)
            return None

    @staticmethod
    def _remove_space(conn: sqlite3.Connection, item_id: str, space_id: str) -> bool:
        removed = conn.execute(
            "delete from item_spaces where item_id = ? and space_id = ?",
            (item_id, space_id),
        )
        return removed.rowcount > 0

    @staticmethod
    def _space(conn: sqlite3.Connection, space_id: str) -> dict[str, Any] | None:
        row = conn.execute(
            f"select {SPACE_COLUMNS} from spaces where id = ?", (space_id,)
        ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _space_tombstoned(conn: sqlite3.Connection, space_id: str) -> bool:
        row = conn.execute(
            "select 1 from space_tombstones where id = ?", (space_id,)
        ).fetchone()
        return row is not None

    def space_changes_since(self, since: int) -> tuple[list[dict[str, Any]], list[str]]:
        """Spaces changed after `since`, and the ids of those deleted after it."""
        with self.read() as conn:
            spaces = [
                dict(row)
                for row in conn.execute(
                    f"select {SPACE_COLUMNS} from spaces where rev > ? order by rev",
                    (since,),
                )
            ]
            deleted = [
                row["id"]
                for row in conn.execute(
                    "select id from space_tombstones where rev > ? order by rev",
                    (since,),
                )
            ]
            return spaces, deleted

    # -- pairing and devices ------------------------------------------------

    @property
    def pc_id(self) -> str:
        """Random, made once per library; how a phone recognizes this PC."""
        with self.read() as conn:
            return conn.execute(
                "select value from meta where key = 'pc_id'"
            ).fetchone()[0]

    def create_pairing_code(self) -> tuple[str, str, str]:
        """A single-use code, when it expires and its key; replaces any unused one."""
        code = secrets.token_urlsafe(16)
        key = secrets.token_urlsafe(32)
        expires_at = iso(self.clock() + PAIRING_LIFETIME)
        with self.write() as conn:
            conn.execute("delete from pairing_codes")
            conn.execute(
                "insert into pairing_codes (code, expires_at, key) values (?, ?, ?)",
                (code, expires_at, key),
            )
        return code, expires_at, key

    def pairing_key(self) -> str | None:
        """The key of the unused, unexpired code, if there is one."""
        with self.read() as conn:
            row = conn.execute(
                "select key from pairing_codes where expires_at > ?", (self.now(),)
            ).fetchone()
        return row["key"] if row else None

    def redeem_pairing_code(
        self, code: str, device_name: str
    ) -> tuple[str, str] | None:
        """The new device's id and token (shown only here), or None for a bad code."""
        with self.write() as conn:
            used = conn.execute(
                "delete from pairing_codes where code = ? and expires_at > ?",
                (code, self.now()),
            )
            if used.rowcount == 0:
                return None
            token = secrets.token_urlsafe(32)
            return self._add_device(conn, device_name, _hash(token)), token

    def ensure_device(self, name: str, token: str) -> None:
        """Registers a known token once; a revoked one stays revoked."""
        if not token:
            return
        digest = _hash(token)
        with self.write() as conn:
            if not conn.execute(
                "select 1 from devices where token_hash = ?", (digest,)
            ).fetchone():
                self._add_device(conn, name, digest)

    def ensure_legacy_device(self, name: str, token: str) -> None:
        """Like `ensure_device` for the token file, which holds one token.

        A new token unpairs the device of the previous one, so replacing the file
        rotates it. That device is remembered by id: names are the owner's.
        """
        if not token:
            return
        digest = _hash(token)
        with self.write() as conn:
            row = conn.execute(
                "select id from devices where token_hash = ?", (digest,)
            ).fetchone()
            if row:
                device_id = row["id"]
            else:
                conn.execute(
                    "update devices set revoked_at = ? where revoked_at is null"
                    " and id = (select value from meta where key = 'legacy_device_id')",
                    (self.now(),),
                )
                device_id = self._add_device(conn, name, digest)
            conn.execute(
                "insert into meta (key, value) values ('legacy_device_id', ?)"
                " on conflict (key) do update set value = excluded.value",
                (device_id,),
            )

    def _add_device(self, conn: sqlite3.Connection, name: str, digest: str) -> str:
        device_id = str(uuid.uuid4())
        conn.execute(
            "insert into devices (id, name, token_hash, created_at) values (?, ?, ?, ?)",
            (device_id, clean(name), digest, self.now()),
        )
        return device_id

    def verify_token(self, token: str) -> bool:
        """Whether a paired device has this token; records that it was seen."""
        if not token:
            return False
        digest = _hash(token)
        # Look up with a read first, so a wrong token never takes the write lock.
        with self.read() as conn:
            rows = conn.execute(
                "select id, token_hash from devices where revoked_at is null"
            ).fetchall()
        device_id = None
        for row in rows:
            if hmac.compare_digest(row["token_hash"], digest):
                device_id = row["id"]
        if device_id is None:
            return False
        try:
            with self.write() as conn:
                seen = conn.execute(
                    "update devices set last_seen_at = ?"
                    " where id = ? and revoked_at is null",
                    (self.now(), device_id),
                )
                return seen.rowcount == 1
        except sqlite3.Error as error:
            # The token was already checked; only the bookkeeping is lost.
            log.warning("Could not record last_seen_at: %s", error)
            return True

    def device_token_hash(self, device_id: str) -> str | None:
        """The token hash of a paired device; None if unknown or unpaired."""
        with self.read() as conn:
            row = conn.execute(
                "select token_hash from devices where id = ? and revoked_at is null",
                (device_id,),
            ).fetchone()
            return row["token_hash"] if row else None

    def is_revoked(self, token: str) -> bool:
        """Whether this token belonged to a device that was unpaired."""
        with self.read() as conn:
            return (
                conn.execute(
                    "select 1 from devices"
                    " where token_hash = ? and revoked_at is not null",
                    (_hash(token),),
                ).fetchone()
                is not None
            )

    def list_devices(self) -> list[dict[str, Any]]:
        with self.read() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    "select id, name, created_at, last_seen_at from devices"
                    " where revoked_at is null order by created_at, rowid"
                )
            ]

    def revoke_device(self, device_id: str) -> bool:
        """Unpairs a device; its token stops working. False if unknown."""
        with self.write() as conn:
            revoked = conn.execute(
                "update devices set revoked_at = ? where id = ? and revoked_at is null",
                (self.now(), device_id),
            )
            return revoked.rowcount > 0

    # -- worker status ------------------------------------------------------

    def worker_status(self) -> dict[str, Any] | None:
        """The most recently seen worker, with the item it is processing."""
        with self.read() as conn:
            row = conn.execute(
                "select w.worker_id, w.last_seen_at, j.item_id from worker_status w"
                " left join jobs j on j.id = w.current_job_id"
                " order by w.last_seen_at desc limit 1"
            ).fetchone()
            if row is None:
                return None
            return {
                "id": row["worker_id"],
                "last_seen_at": row["last_seen_at"],
                "current_item_id": row["item_id"],
            }

    # -- import -------------------------------------------------------------

    def import_item(self, row: dict[str, Any]) -> bool:
        """Copies one item from the old database keeping its id, dates and results.

        Returns False when it is already here (same id or canonical URL), so
        running an import twice adds nothing. An unfinished item gets a job.
        """
        item_id = str(row["id"])
        with self.write() as conn:
            if conn.execute(
                "select 1 from items where id = ? or canonical_url = ?",
                (item_id, row["canonical_url"]),
            ).fetchone():
                return False
            status = row.get("status") or "pending"
            unfinished = status in ("pending", "processing")
            now = self.now()
            conn.execute(
                "insert into items (id, url, canonical_url, source, status, last_error,"
                " captured_from, title, author, published_at, thumbnail_url, summary,"
                " key_points, tags, content_type, language, metadata, content_md,"
                " created_at, updated_at, processed_at, rev)"
                " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item_id,
                    row["url"],
                    row["canonical_url"],
                    row["source"],
                    "pending" if unfinished else status,
                    clean(row.get("last_error")),
                    row.get("captured_from") or "web",
                    clean(row.get("title")),
                    clean(row.get("author")),
                    _iso_or_none(row.get("published_at")),
                    clean(row.get("thumbnail_url")),
                    clean(row.get("summary")),
                    json.dumps(clean(list(row.get("key_points") or []))),
                    json.dumps(clean(list(row.get("tags") or []))),
                    row.get("content_type"),
                    clean(row.get("language")),
                    json.dumps(clean(dict(row.get("metadata") or {}))),
                    clean(row.get("content_md")),
                    _iso_or_none(row.get("created_at")) or now,
                    _iso_or_none(row.get("updated_at")) or now,
                    _iso_or_none(row.get("processed_at")),
                    self.next_rev(conn),
                ),
            )
            self.reindex(conn, item_id)
            if unfinished:
                self.enqueue(conn, item_id)
            return True


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _prefixed(alias: str) -> str:
    return ", ".join(f"{alias}.{c.strip()}" for c in ITEM_COLUMNS.split(","))


def _in_space(alias: str, space: str | None) -> tuple[str, tuple[str, ...]]:
    """A `where` condition on the items table named `alias`, and its parameters."""
    if space is None:
        return "1", ()
    member = f"select 1 from item_spaces m where m.item_id = {alias}.id"
    if space == INBOX:
        return f"not exists ({member})", ()
    return f"exists ({member} and m.space_id = ?)", (space,)


def _iso_or_none(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return iso(value)
    return str(value)
