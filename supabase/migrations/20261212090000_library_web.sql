-- What the web app needs to show the library: live updates, search and retry.

-- Live updates. Realtime applies the tables' row level security, so each user
-- only receives changes to their own items.
alter publication supabase_realtime add table public.items, public.worker_heartbeats;

-- Full-text search over the owner's items, best matches first. Runs as the
-- caller, so row level security keeps it to their own items.
create function public.search_items(p_query text, p_limit integer default 50)
returns setof public.items
language sql
stable
security invoker
set search_path = ''
as $$
  select i.*
    from public.items as i,
         websearch_to_tsquery('public.kura_spanish', p_query) as q
   where i.fts @@ q
   order by ts_rank_cd(i.fts, q) desc, i.created_at desc
   limit least(greatest(coalesce(p_limit, 50), 1), 200);
$$;

comment on function public.search_items(text, integer) is
  'Searches the caller''s items by words (Spanish stemming, accents ignored); title and tags weigh most.';

revoke all on function public.search_items(text, integer) from public, anon;
grant execute on function public.search_items(text, integer) to authenticated;

-- Sends a failed item back to the queue with a fresh set of attempts. Users
-- cannot write jobs, so this runs as the owner after checking the caller owns
-- the item.
create function public.retry_item(p_item_id uuid)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_owner uuid := auth.uid();
begin
  if v_owner is null then
    raise exception 'not signed in' using errcode = '42501';
  end if;

  update public.items as i
     set status = 'pending', last_error = null, updated_at = now()
   where i.id = p_item_id and i.owner_id = v_owner and i.status = 'failed';
  if not found then
    raise exception 'no failed item % to retry', p_item_id using errcode = 'P0002';
  end if;

  update public.jobs as j
     set status = 'queued', attempts = 0, available_at = now(), locked_by = null,
         locked_at = null, last_error = null, updated_at = now()
   where j.item_id = p_item_id and j.owner_id = v_owner;
  if not found then
    insert into public.jobs (item_id, owner_id) values (p_item_id, v_owner);
  end if;
end;
$$;

comment on function public.retry_item(uuid) is
  'Requeues one of the caller''s failed items with its attempts reset.';

revoke all on function public.retry_item(uuid) from public, anon;
grant execute on function public.retry_item(uuid) to authenticated;
