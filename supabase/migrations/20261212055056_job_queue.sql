-- Job queue for the worker that runs on the owner's PC.
--
-- The worker connects straight to Postgres (DATABASE_URL) and drives jobs only
-- through these functions. None of them is exposed to the API roles: they trust
-- the worker id they receive.
--
-- Lifecycle: queued -> running (claim) -> done (complete)
--                                      -> queued again with backoff (fail, retryable)
--                                      -> failed (fail, permanent or out of attempts)
-- A running job whose worker stops renewing its lock (heartbeat) for longer than
-- the lease is claimed again, or failed when it has no attempts left.

create table public.worker_heartbeats (
  worker_id text primary key,
  version text not null,
  started_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  current_job_id bigint references public.jobs (id) on delete set null
);

alter table public.worker_heartbeats enable row level security;

revoke all on public.worker_heartbeats from anon;
revoke insert, update, delete, truncate, references, trigger
  on public.worker_heartbeats from authenticated;

-- Kura is single-user: whoever is signed in may see whether the worker is on.
create policy "signed-in users can see worker heartbeats"
  on public.worker_heartbeats for select to authenticated
  using (true);

create index jobs_running_locked_at_idx on public.jobs (locked_at) where status = 'running';

-- claim_job ---------------------------------------------------------------------

create function public.claim_job(p_worker_id text, p_lease interval default interval '15 minutes')
returns table (
  job_id bigint,
  item_id uuid,
  owner_id uuid,
  url text,
  canonical_url text,
  source text,
  attempts integer
)
language plpgsql
set search_path = ''
as $$
declare
  v_job public.jobs;
begin
  -- Jobs abandoned by a stopped worker with no attempts left fail for good.
  with abandoned as (
    update public.jobs as j
       set status = 'failed',
           locked_by = null,
           locked_at = null,
           last_error = 'The worker stopped while processing this item.'
     where j.status = 'running'
       and j.locked_at < now() - p_lease
       and j.attempts >= j.max_attempts
    returning j.item_id, j.last_error
  )
  update public.items as i
     set status = 'failed', last_error = a.last_error
    from abandoned as a
   where i.id = a.item_id;

  select * into v_job
    from public.jobs as j
   where (j.status = 'queued' and j.available_at <= now())
      or (j.status = 'running' and j.locked_at < now() - p_lease)
   order by j.priority desc, j.available_at, j.id
   limit 1
   for update skip locked;

  if not found then
    return;
  end if;

  update public.jobs as j
     set status = 'running',
         attempts = j.attempts + 1,
         locked_by = p_worker_id,
         locked_at = now()
   where j.id = v_job.id
  returning * into v_job;

  update public.items as i set status = 'processing' where i.id = v_job.item_id;

  return query
  select v_job.id, i.id, i.owner_id, i.url, i.canonical_url, i.source, v_job.attempts
    from public.items as i
   where i.id = v_job.item_id;
end;
$$;

-- complete_job --------------------------------------------------------------------

create function public.complete_job(p_job_id bigint, p_worker_id text)
returns void
language plpgsql
set search_path = ''
as $$
declare
  v_item_id uuid;
begin
  update public.jobs as j
     set status = 'done', locked_by = null, locked_at = null, last_error = null
   where j.id = p_job_id and j.status = 'running' and j.locked_by = p_worker_id
  returning j.item_id into v_item_id;

  if v_item_id is null then
    raise exception 'job % is not running under worker %', p_job_id, p_worker_id;
  end if;

  update public.items as i
     set status = 'done', last_error = null, processed_at = now()
   where i.id = v_item_id;
end;
$$;

-- fail_job --------------------------------------------------------------------------

-- Retries wait 30 s, 60 s, 120 s... doubling per attempt, at most one hour.
create function public.fail_job(
  p_job_id bigint,
  p_worker_id text,
  p_error text,
  p_retryable boolean default true
)
returns text
language plpgsql
set search_path = ''
as $$
declare
  v_job public.jobs;
  v_status text;
  v_error text := coalesce(nullif(p_error, ''), 'Unknown error');
begin
  select * into v_job
    from public.jobs as j
   where j.id = p_job_id and j.status = 'running' and j.locked_by = p_worker_id
   for update;

  if not found then
    raise exception 'job % is not running under worker %', p_job_id, p_worker_id;
  end if;

  if p_retryable and v_job.attempts < v_job.max_attempts then
    v_status := 'queued';
    update public.jobs as j
       set status = 'queued',
           locked_by = null,
           locked_at = null,
           last_error = v_error,
           available_at = now() + least(
             interval '30 seconds' * power(2, v_job.attempts - 1),
             interval '1 hour'
           )
     where j.id = p_job_id;
    update public.items as i set status = 'pending', last_error = v_error where i.id = v_job.item_id;
  else
    v_status := 'failed';
    update public.jobs as j
       set status = 'failed', locked_by = null, locked_at = null, last_error = v_error
     where j.id = p_job_id;
    update public.items as i set status = 'failed', last_error = v_error where i.id = v_job.item_id;
  end if;

  return v_status;
end;
$$;

-- worker_heartbeat --------------------------------------------------------------------

create function public.worker_heartbeat(p_worker_id text, p_version text, p_job_id bigint default null)
returns void
language plpgsql
set search_path = ''
as $$
declare
  -- The job may have been deleted with its item; the heartbeat must still land.
  v_job_id bigint := (select j.id from public.jobs as j where j.id = p_job_id);
begin
  insert into public.worker_heartbeats as h (worker_id, version, current_job_id)
  values (p_worker_id, p_version, v_job_id)
  on conflict (worker_id) do update
    set version = excluded.version,
        last_seen_at = now(),
        current_job_id = excluded.current_job_id;

  -- Renew the lease of the job this worker is processing.
  if p_job_id is not null then
    update public.jobs as j
       set locked_at = now()
     where j.id = p_job_id and j.status = 'running' and j.locked_by = p_worker_id;
  end if;
end;
$$;

-- Privileges ----------------------------------------------------------------------------

revoke execute on function public.claim_job(text, interval) from public, anon, authenticated, service_role;
revoke execute on function public.complete_job(bigint, text) from public, anon, authenticated, service_role;
revoke execute on function public.fail_job(bigint, text, text, boolean) from public, anon, authenticated, service_role;
revoke execute on function public.worker_heartbeat(text, text, bigint) from public, anon, authenticated, service_role;
