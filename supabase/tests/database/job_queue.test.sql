-- Job queue used by the worker on the owner's PC: claim with SKIP LOCKED,
-- complete, fail with exponential backoff, heartbeat and stale-lock recovery.
begin;
create extension if not exists pgtap with schema extensions;

select plan(32);

-- Structure and privileges ---------------------------------------------------

select has_function('public', 'claim_job', array['text', 'interval'], 'claim_job exists');
select has_function('public', 'complete_job', array['bigint', 'text'], 'complete_job exists');
select has_function('public', 'fail_job', array['bigint', 'text', 'text', 'boolean'], 'fail_job exists');
select has_function('public', 'worker_heartbeat', array['text', 'text', 'bigint'], 'worker_heartbeat exists');

select ok(
  not exists (
    select 1
      from unnest(array[
        'public.claim_job(text, interval)',
        'public.complete_job(bigint, text)',
        'public.fail_job(bigint, text, text, boolean)',
        'public.worker_heartbeat(text, text, bigint)'
      ]) as f(signature)
     cross join unnest(array['anon', 'authenticated', 'service_role']) as r(role_name)
     where has_function_privilege(r.role_name, f.signature, 'execute')
  ),
  'no API role can run the queue functions; only the worker database connection can'
);

select ok(
  (select relrowsecurity from pg_class where oid = 'public.worker_heartbeats'::regclass),
  'worker_heartbeats has row level security'
);
select ok(
  has_table_privilege('authenticated', 'public.worker_heartbeats', 'select'),
  'signed-in users can read the heartbeat to know whether the worker is on'
);
select ok(
  not has_table_privilege('authenticated', 'public.worker_heartbeats', 'insert')
  and not has_table_privilege('authenticated', 'public.worker_heartbeats', 'update')
  and not has_table_privilege('anon', 'public.worker_heartbeats', 'select'),
  'clients cannot write heartbeats and anonymous visitors cannot read them'
);

-- Fixtures --------------------------------------------------------------------

-- Jobs already in the local database must not interfere; rolled back at the end.
update public.jobs set status = 'done' where status in ('queued', 'running');

insert into auth.users (id, email, aud, role) values
  ('11111111-1111-1111-1111-111111111111', 'owner@kura.test', 'authenticated', 'authenticated');

create temporary table captured as
select * from public.capture_item(
  '11111111-1111-1111-1111-111111111111', 'https://a.example.com/1', 'https://a.example.com/1', 'article', 'web');
insert into captured select * from public.capture_item(
  '11111111-1111-1111-1111-111111111111', 'https://a.example.com/2', 'https://a.example.com/2', 'article', 'web');

-- The second capture is the older job, so it must be claimed first.
update public.jobs set available_at = now() - interval '1 minute'
 where item_id = (select item_id from captured offset 1 limit 1);

create temporary table first_job as select * from public.claim_job('pc-1');

-- Claiming --------------------------------------------------------------------

select is(
  (select item_id from first_job),
  (select item_id from captured offset 1 limit 1),
  'claim_job takes the job that has waited longest'
);
select is(
  (select canonical_url from first_job),
  'https://a.example.com/2',
  'claim_job returns what the worker needs to process the item'
);
select results_eq(
  $$ select status, attempts, locked_by from public.jobs where id = (select job_id from first_job) $$,
  $$ values ('running'::text, 1, 'pc-1'::text) $$,
  'a claimed job is running, counts the attempt and records the worker'
);
select is(
  (select status from public.items where id = (select item_id from first_job)),
  'processing',
  'the claimed item shows as processing'
);

create temporary table second_job as select * from public.claim_job('pc-1');
select is(
  (select item_id from second_job),
  (select item_id from captured limit 1),
  'the next claim takes the remaining job'
);
select is_empty(
  $$ select * from public.claim_job('pc-1') $$,
  'claim_job returns nothing when no job is waiting'
);

-- Completing ------------------------------------------------------------------

do $$ begin perform public.complete_job((select job_id from first_job), 'pc-1'); end $$;
select results_eq(
  $$ select j.status, i.status, i.processed_at is not null, j.locked_by is null
       from public.jobs j join public.items i on i.id = j.item_id
      where j.id = (select job_id from first_job) $$,
  $$ values ('done'::text, 'done'::text, true, true) $$,
  'complete_job marks the job and its item as done'
);
select throws_ok(
  $$ select public.complete_job((select job_id from second_job), 'pc-2') $$,
  'P0001', null,
  'a worker cannot complete a job held by another worker'
);

-- Failing and retrying ----------------------------------------------------------

select is(
  public.fail_job((select job_id from second_job), 'pc-1', 'timeout fetching page', true),
  'queued',
  'a retryable failure puts the job back in the queue'
);
select results_eq(
  $$ select j.status, j.available_at, j.locked_by is null, i.status, i.last_error
       from public.jobs j join public.items i on i.id = j.item_id
      where j.id = (select job_id from second_job) $$,
  $$ values ('queued'::text, now() + interval '30 seconds', true, 'pending'::text, 'timeout fetching page'::text) $$,
  'the first retry waits 30 seconds and the item shows the error'
);
select is_empty(
  $$ select * from public.claim_job('pc-1') $$,
  'a job waiting for its retry time is not claimed early'
);

update public.jobs set available_at = now() - interval '1 second', attempts = 2
 where id = (select job_id from second_job);
select is((select job_id from public.claim_job('pc-1')), (select job_id from second_job), 'the job is claimed again once its retry time arrives');
do $$ begin perform public.fail_job((select job_id from second_job), 'pc-1', 'timeout again', true); end $$;
select is(
  (select available_at from public.jobs where id = (select job_id from second_job)),
  now() + interval '120 seconds',
  'the wait doubles with each attempt (third attempt: 120 seconds)'
);

update public.jobs set available_at = now() - interval '1 second', attempts = 4
 where id = (select job_id from second_job);
do $$ begin perform public.claim_job('pc-1'); end $$;
select is(
  public.fail_job((select job_id from second_job), 'pc-1', 'still failing', true),
  'failed',
  'the job fails for good once it has used all its attempts'
);
select results_eq(
  $$ select i.status, i.last_error from public.items i where i.id = (select item_id from second_job) $$,
  $$ values ('failed'::text, 'still failing'::text) $$,
  'the item shows as failed with the last error'
);

create temporary table third as select * from public.capture_item(
  '11111111-1111-1111-1111-111111111111', 'https://a.example.com/3', 'https://a.example.com/3', 'article', 'web');
create temporary table third_job as select * from public.claim_job('pc-1');
select is(
  public.fail_job((select job_id from third_job), 'pc-1', 'unsupported page', false),
  'failed',
  'a permanent failure fails the job without retrying'
);

-- Stale locks -------------------------------------------------------------------

create temporary table fourth as select * from public.capture_item(
  '11111111-1111-1111-1111-111111111111', 'https://a.example.com/4', 'https://a.example.com/4', 'article', 'web');
create temporary table fourth_job as select * from public.claim_job('pc-1');
update public.jobs set locked_at = now() - interval '20 minutes' where id = (select job_id from fourth_job);

create temporary table reclaimed as select * from public.claim_job('pc-2');
select results_eq(
  $$ select job_id, attempts from reclaimed $$,
  $$ select job_id, 2 from fourth_job $$,
  'a job whose worker stopped renewing its lock is claimed again by another worker'
);

update public.jobs set locked_at = now() - interval '20 minutes', attempts = 5
 where id = (select job_id from fourth_job);
select is_empty($$ select * from public.claim_job('pc-2') $$, 'a stale job with no attempts left is not claimed');
select results_eq(
  $$ select j.status, i.status, i.last_error
       from public.jobs j join public.items i on i.id = j.item_id
      where j.id = (select job_id from fourth_job) $$,
  $$ values ('failed'::text, 'failed'::text, 'The worker stopped while processing this item.'::text) $$,
  'it is failed instead, with an explanation'
);

-- Heartbeat ---------------------------------------------------------------------

create temporary table fifth as select * from public.capture_item(
  '11111111-1111-1111-1111-111111111111', 'https://a.example.com/5', 'https://a.example.com/5', 'article', 'web');
create temporary table fifth_job as select * from public.claim_job('pc-3');
update public.jobs set locked_at = now() - interval '10 minutes' where id = (select job_id from fifth_job);

do $$ begin perform public.worker_heartbeat('pc-3', '0.1.0', (select job_id from fifth_job)); end $$;
select results_eq(
  $$ select version, last_seen_at, current_job_id from public.worker_heartbeats where worker_id = 'pc-3' $$,
  $$ select '0.1.0'::text, now(), job_id from fifth_job $$,
  'worker_heartbeat records when the worker was last seen and what it is doing'
);
select is(
  (select locked_at from public.jobs where id = (select job_id from fifth_job)),
  now(),
  'the heartbeat renews the lock of the job the worker holds'
);

do $$ begin perform public.worker_heartbeat('pc-3', '0.1.1', null); end $$;
select results_eq(
  $$ select count(*)::int, max(version), bool_and(current_job_id is null) from public.worker_heartbeats where worker_id = 'pc-3' $$,
  $$ values (1, '0.1.1'::text, true) $$,
  'a later heartbeat updates the same row'
);

select lives_ok(
  $$ select public.worker_heartbeat('pc-3', '0.1.1', 999999999) $$,
  'a heartbeat naming a job that no longer exists still records the worker'
);
select results_eq(
  $$ select last_seen_at, current_job_id from public.worker_heartbeats where worker_id = 'pc-3' $$,
  $$ values (now(), null::bigint) $$,
  'it records no current job in that case'
);

select * from finish();
rollback;
