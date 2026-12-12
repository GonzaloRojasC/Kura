-- capture_item: the single write path for a shared link.
-- Saves the item and enqueues its processing job in one transaction, or
-- returns the existing item when this owner already saved the canonical URL.
--
-- It trusts p_owner_id, so only the server may call it: the capture endpoint
-- verifies the user's session and then calls it with the service role.

create function public.capture_item(
  p_owner_id uuid,
  p_url text,
  p_canonical_url text,
  p_source text,
  p_captured_from text
)
returns table (item_id uuid, item_status text, duplicate boolean)
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_id uuid;
  v_status text;
begin
  insert into public.items as i (owner_id, url, canonical_url, source, captured_from)
  values (p_owner_id, p_url, p_canonical_url, p_source, p_captured_from)
  on conflict (owner_id, canonical_url) do nothing
  returning i.id, i.status into v_id, v_status;

  if v_id is not null then
    insert into public.jobs (item_id, owner_id) values (v_id, p_owner_id);
    return query select v_id, v_status, false;
    return;
  end if;

  select i.id, i.status into v_id, v_status
    from public.items as i
   where i.owner_id = p_owner_id
     and i.canonical_url = p_canonical_url;

  return query select v_id, v_status, true;
end;
$$;

-- Supabase grants execute on new functions to the client roles by default.
revoke execute on function public.capture_item(uuid, text, text, text, text)
  from public, anon, authenticated;
grant execute on function public.capture_item(uuid, text, text, text, text)
  to service_role;
