-- Phase 1 schema: captured items, the processing queue, Spanish full-text
-- search and single-user row level security.

-- Spanish search that ignores accents ----------------------------------------
-- "informacion" must find "información": phone keyboards often skip accents.

create extension if not exists unaccent with schema extensions;

create text search configuration public.kura_spanish (copy = pg_catalog.spanish);

alter text search configuration public.kura_spanish
  alter mapping for hword, hword_part, word
  with extensions.unaccent, spanish_stem;

-- Shared helpers --------------------------------------------------------------

create function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at := now();
  return new;
end;
$$;

-- Items: one row per saved link ----------------------------------------------

create table public.items (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null default auth.uid() references auth.users (id) on delete cascade,
  url text not null,
  canonical_url text not null,
  source text not null check (
    source in ('youtube', 'tiktok', 'instagram', 'facebook', 'x', 'linkedin', 'pinterest', 'article')
  ),
  status text not null default 'pending' check (
    status in ('pending', 'processing', 'done', 'failed')
  ),
  last_error text,
  captured_from text not null check (
    captured_from in ('android', 'ios', 'extension', 'web')
  ),
  title text,
  author text,
  published_at timestamptz,
  thumbnail_url text,
  content_md text,
  summary text,
  key_points jsonb not null default '[]'::jsonb,
  tags text[] not null default '{}',
  content_type text check (
    content_type in ('tutorial', 'news', 'job_offer', 'opinion', 'resource', 'other')
  ),
  language text,
  metadata jsonb not null default '{}'::jsonb,
  fts tsvector,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  processed_at timestamptz,
  seen_at timestamptz,
  constraint items_owner_canonical_url_key unique (owner_id, canonical_url),
  -- Lets jobs reference (id, owner_id) so a job always shares its item's owner.
  constraint items_id_owner_key unique (id, owner_id)
);

comment on column public.items.canonical_url is
  'Normalized URL (tracking parameters removed, short links resolved); used to avoid duplicates.';
comment on column public.items.fts is
  'Search vector maintained by the items_set_fts trigger: title and tags (A), summary (B), content (C).';

-- Computed in a trigger instead of a generated column because array_to_string
-- is not immutable. It runs on every write, so a client cannot leave a
-- tampered vector behind. Content is capped so long transcripts stay under
-- the tsvector size limit.
create function public.items_set_fts()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.fts :=
    setweight(to_tsvector('public.kura_spanish', coalesce(new.title, '')), 'A') ||
    setweight(to_tsvector('public.kura_spanish', array_to_string(new.tags, ' ')), 'A') ||
    setweight(to_tsvector('public.kura_spanish', coalesce(new.summary, '')), 'B') ||
    setweight(to_tsvector('public.kura_spanish', left(coalesce(new.content_md, ''), 200000)), 'C');
  return new;
end;
$$;

create trigger items_set_fts
  before insert or update on public.items
  for each row execute function public.items_set_fts();

create trigger items_set_updated_at
  before update on public.items
  for each row execute function public.set_updated_at();

create index items_fts_idx on public.items using gin (fts);
create index items_owner_created_at_idx on public.items (owner_id, created_at desc);

-- Jobs: the processing queue the PC worker claims from -----------------------
-- Only privileged sessions (the capture endpoint and the worker) write here.

create table public.jobs (
  id bigint generated always as identity primary key,
  item_id uuid not null,
  owner_id uuid not null references auth.users (id) on delete cascade,
  kind text not null default 'process' check (kind in ('process')),
  status text not null default 'queued' check (
    status in ('queued', 'running', 'done', 'failed')
  ),
  priority integer not null default 0,
  attempts integer not null default 0,
  max_attempts integer not null default 5,
  available_at timestamptz not null default now(),
  locked_by text,
  locked_at timestamptz,
  last_error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint jobs_item_owner_fkey foreign key (item_id, owner_id)
    references public.items (id, owner_id) on delete cascade
);

create trigger jobs_set_updated_at
  before update on public.jobs
  for each row execute function public.set_updated_at();

-- Matches the worker's claim query: queued jobs by priority, then due time.
create index jobs_claim_idx on public.jobs (priority desc, available_at)
  where status = 'queued';
create index jobs_item_id_idx on public.jobs (item_id);

-- Row level security ----------------------------------------------------------
-- Each account sees only its own rows. Anonymous visitors have no policies,
-- so they see nothing. Jobs are read-only for signed-in users.

alter table public.items enable row level security;
alter table public.jobs enable row level security;

-- Supabase grants every table privilege to the client roles by default.
-- TRUNCATE ignores row level security, so trim the grants to what the
-- policies below actually allow.
revoke all on public.items, public.jobs from anon;
revoke truncate, references, trigger on public.items from authenticated;
revoke insert, update, delete, truncate, references, trigger on public.jobs from authenticated;
revoke all on sequence public.jobs_id_seq from anon, authenticated;

create policy "Owners can read their items"
  on public.items for select to authenticated
  using ((select auth.uid()) = owner_id);

create policy "Owners can save their items"
  on public.items for insert to authenticated
  with check ((select auth.uid()) = owner_id);

create policy "Owners can update their items"
  on public.items for update to authenticated
  using ((select auth.uid()) = owner_id)
  with check ((select auth.uid()) = owner_id);

create policy "Owners can delete their items"
  on public.items for delete to authenticated
  using ((select auth.uid()) = owner_id);

create policy "Owners can read their jobs"
  on public.jobs for select to authenticated
  using ((select auth.uid()) = owner_id);
