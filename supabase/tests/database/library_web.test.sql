begin;
select plan(17);

-- Realtime ----------------------------------------------------------------

select is(
  (select array_agg(tablename::text order by tablename::text)
     from pg_publication_tables
    where pubname = 'supabase_realtime' and schemaname = 'public'),
  array['items', 'worker_heartbeats'],
  'items and worker heartbeats are published to Realtime, jobs are not'
);

-- Privileges --------------------------------------------------------------

select ok(not has_function_privilege('anon', 'public.search_items(text, integer)', 'execute'),
  'anonymous visitors cannot search');
select ok(not has_function_privilege('anon', 'public.retry_item(uuid)', 'execute'),
  'anonymous visitors cannot retry');
select ok(has_function_privilege('authenticated', 'public.search_items(text, integer)', 'execute'),
  'signed-in users can search');
select ok(has_function_privilege('authenticated', 'public.retry_item(uuid)', 'execute'),
  'signed-in users can retry');

-- Fixtures ----------------------------------------------------------------

insert into auth.users (id, email, aud, role) values
  ('31111111-1111-1111-1111-111111111111', 'lib-owner@kura.test', 'authenticated', 'authenticated'),
  ('32222222-2222-2222-2222-222222222222', 'lib-other@kura.test', 'authenticated', 'authenticated');

insert into public.items (id, owner_id, url, canonical_url, source, captured_from, title, tags, summary, content_md, status, last_error)
values
  ('a1111111-0000-0000-0000-000000000001', '31111111-1111-1111-1111-111111111111',
   'https://e.com/1', 'https://e.com/1', 'article', 'web',
   'Cómo organizar tus enlaces guardados', '{productividad}', 'Una guía.', 'Texto.', 'done', null),
  ('a1111111-0000-0000-0000-000000000002', '31111111-1111-1111-1111-111111111111',
   'https://e.com/2', 'https://e.com/2', 'youtube', 'android',
   'Arroz perfecto', '{cocina,arroz}', 'Receta de arroz.', 'Al final hablamos de enlaces.', 'failed', 'Timeout'),
  ('a1111111-0000-0000-0000-000000000003', '32222222-2222-2222-2222-222222222222',
   'https://e.com/3', 'https://e.com/3', 'article', 'web',
   'Enlaces de otra persona', '{}', null, null, 'failed', 'Timeout');

insert into public.jobs (item_id, owner_id, status, attempts, available_at, last_error) values
  ('a1111111-0000-0000-0000-000000000002', '31111111-1111-1111-1111-111111111111', 'failed', 5, now() + interval '1 hour', 'Timeout'),
  ('a1111111-0000-0000-0000-000000000003', '32222222-2222-2222-2222-222222222222', 'failed', 5, now() + interval '1 hour', 'Timeout');

-- Search ------------------------------------------------------------------

set local role authenticated;
set local request.jwt.claims to '{"sub": "31111111-1111-1111-1111-111111111111", "role": "authenticated"}';

select results_eq(
  $$ select id::text from public.search_items('enlaces') $$,
  $$ values ('a1111111-0000-0000-0000-000000000001'), ('a1111111-0000-0000-0000-000000000002') $$,
  'search returns the caller''s matches, a title match before a content match'
);
select results_eq(
  $$ select id::text from public.search_items('guia guardado') $$,
  $$ values ('a1111111-0000-0000-0000-000000000001') $$,
  'search ignores accents (guía) and matches word forms (guardados)'
);
select results_eq(
  $$ select id::text from public.search_items('arroz -receta') $$,
  $$ select null::text where false $$,
  'search understands web-style operators'
);
select is(
  (select count(*) from public.search_items('enlaces', 1))::int, 1,
  'search honours the limit'
);
select is(
  (select count(*) from public.search_items('persona'))::int, 0,
  'search never returns another user''s items'
);

-- Retry -------------------------------------------------------------------

do $$ begin perform public.retry_item('a1111111-0000-0000-0000-000000000002'); end $$;

select results_eq(
  $$ select status, last_error from public.items where id = 'a1111111-0000-0000-0000-000000000002' $$,
  $$ values ('pending'::text, null::text) $$,
  'retry puts the item back to pending and clears its error'
);
select results_eq(
  $$ select status, attempts, available_at <= now(), last_error
       from public.jobs where item_id = 'a1111111-0000-0000-0000-000000000002' $$,
  $$ values ('queued'::text, 0, true, null::text) $$,
  'retry requeues the job now with its attempts reset'
);
select throws_ok(
  $$ select public.retry_item('a1111111-0000-0000-0000-000000000002') $$,
  'P0002', null,
  'an item that is not failed cannot be retried'
);
select throws_ok(
  $$ select public.retry_item('a1111111-0000-0000-0000-000000000001') $$,
  'P0002', null,
  'a done item cannot be retried'
);
select throws_ok(
  $$ select public.retry_item('a1111111-0000-0000-0000-000000000003') $$,
  'P0002', null,
  'another user''s item cannot be retried'
);

reset role;
select results_eq(
  $$ select i.status, j.attempts from public.items i join public.jobs j on j.item_id = i.id
      where i.id = 'a1111111-0000-0000-0000-000000000003' $$,
  $$ values ('failed'::text, 5) $$,
  'the other user''s item and job stay untouched'
);

set local role authenticated;
set local request.jwt.claims to '{"role": "authenticated"}';
select throws_ok(
  $$ select public.retry_item('a1111111-0000-0000-0000-000000000002') $$,
  '42501', null,
  'retry needs a signed-in user'
);

select * from finish();
rollback;
