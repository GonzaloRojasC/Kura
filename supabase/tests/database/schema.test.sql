-- Phase 1 schema contract: items, jobs, Spanish full-text search and
-- single-user row level security. Run with `npx supabase test db`.
begin;
create extension if not exists pgtap with schema extensions;

select plan(28);

-- Structure -----------------------------------------------------------------

select has_table('public', 'items', 'items table exists');
select has_table('public', 'jobs', 'jobs table exists');
select ok(
  (select relrowsecurity from pg_class where oid = 'public.items'::regclass),
  'row level security is enabled on items'
);
select ok(
  (select relrowsecurity from pg_class where oid = 'public.jobs'::regclass),
  'row level security is enabled on jobs'
);

-- Privileges: TRUNCATE bypasses row level security, so no client role may
-- hold it, and jobs stay read-only for signed-in users.

select ok(
  not has_table_privilege('anon', 'public.items', 'select,insert,update,delete,truncate'),
  'anonymous visitors hold no privileges on items'
);
select ok(
  not has_table_privilege('anon', 'public.jobs', 'select,insert,update,delete,truncate'),
  'anonymous visitors hold no privileges on jobs'
);
select ok(
  not has_table_privilege('authenticated', 'public.items', 'truncate'),
  'signed-in users cannot truncate items'
);
select ok(
  not has_table_privilege('authenticated', 'public.jobs', 'insert,update,delete,truncate'),
  'signed-in users can only read jobs'
);

-- Fixtures: the owner and a second account -----------------------------------

insert into auth.users (id, email, aud, role) values
  ('11111111-1111-1111-1111-111111111111', 'owner@kura.test', 'authenticated', 'authenticated'),
  ('22222222-2222-2222-2222-222222222222', 'other@kura.test', 'authenticated', 'authenticated');

-- As the owner ---------------------------------------------------------------

set local role authenticated;
set local request.jwt.claims to '{"sub": "11111111-1111-1111-1111-111111111111", "role": "authenticated"}';

select lives_ok(
  $$ insert into public.items (url, canonical_url, source, captured_from, title, summary, tags)
     values ('https://www.youtube.com/watch?v=abc&si=xyz',
             'https://www.youtube.com/watch?v=abc',
             'youtube', 'android',
             'Información sobre Airflow',
             'Vacantes remotas de ingeniería de datos',
             array['airflow', 'dbt']) $$,
  'the owner can save an item'
);

select is(
  (select owner_id from public.items where canonical_url = 'https://www.youtube.com/watch?v=abc'),
  '11111111-1111-1111-1111-111111111111'::uuid,
  'owner_id defaults to the signed-in user'
);

select is(
  (select status from public.items where canonical_url = 'https://www.youtube.com/watch?v=abc'),
  'pending',
  'new items start as pending'
);

select throws_ok(
  $$ insert into public.items (url, canonical_url, source, captured_from)
     values ('https://youtu.be/abc', 'https://www.youtube.com/watch?v=abc', 'youtube', 'web') $$,
  '23505', null,
  'the same canonical URL cannot be saved twice'
);

select throws_ok(
  $$ insert into public.items (url, canonical_url, source, captured_from, status)
     values ('https://example.com/a', 'https://example.com/a', 'article', 'web', 'archived') $$,
  '23514', null,
  'an unknown status is rejected'
);

select throws_ok(
  $$ insert into public.items (url, canonical_url, source, captured_from)
     values ('https://example.com/b', 'https://example.com/b', 'myspace', 'web') $$,
  '23514', null,
  'an unknown source is rejected'
);

select throws_ok(
  $$ insert into public.items (owner_id, url, canonical_url, source, captured_from)
     values ('22222222-2222-2222-2222-222222222222',
             'https://example.com/c', 'https://example.com/c', 'article', 'web') $$,
  '42501', null,
  'the owner cannot save items for another account'
);

select is(
  (select count(*)::int from public.items
    where fts @@ websearch_to_tsquery('public.kura_spanish', 'informacion')),
  1,
  'search ignores accents'
);

select is(
  (select count(*)::int from public.items
    where fts @@ websearch_to_tsquery('public.kura_spanish', 'vacante')),
  1,
  'search matches Spanish word stems'
);

select is(
  (select count(*)::int from public.items
    where fts @@ websearch_to_tsquery('public.kura_spanish', 'dbt')),
  1,
  'search covers tags'
);

update public.items set fts = to_tsvector('simple', 'tampered')
 where canonical_url = 'https://www.youtube.com/watch?v=abc';

select is(
  (select count(*)::int from public.items
    where fts @@ websearch_to_tsquery('public.kura_spanish', 'airflow')),
  1,
  'the search vector is always recomputed, even if a client writes it'
);

select throws_ok(
  $$ insert into public.jobs (item_id, owner_id)
     select id, owner_id from public.items limit 1 $$,
  '42501', null,
  'signed-in users cannot enqueue jobs directly'
);

-- As another account ---------------------------------------------------------

set local request.jwt.claims to '{"sub": "22222222-2222-2222-2222-222222222222", "role": "authenticated"}';

select is_empty(
  $$ select id from public.items $$,
  'another account cannot see the owner''s items'
);

update public.items set title = 'changed by another account';

-- As an anonymous visitor ----------------------------------------------------

set local role anon;
set local request.jwt.claims to '{"role": "anon"}';

select throws_ok(
  $$ select id from public.items $$,
  '42501', null,
  'anonymous visitors cannot read items'
);

select throws_ok(
  $$ insert into public.items (url, canonical_url, source, captured_from)
     values ('https://example.com/d', 'https://example.com/d', 'article', 'web') $$,
  '42501', null,
  'anonymous visitors cannot save items'
);

-- Back to a privileged session (as the worker would be) -----------------------

reset role;

select is(
  (select title from public.items where canonical_url = 'https://www.youtube.com/watch?v=abc'),
  'Información sobre Airflow',
  'another account cannot modify the owner''s items'
);

insert into public.jobs (item_id, owner_id)
select id, owner_id from public.items where canonical_url = 'https://www.youtube.com/watch?v=abc';

select is(
  (select status from public.jobs limit 1),
  'queued',
  'new jobs start as queued'
);

select throws_ok(
  $$ insert into public.jobs (item_id, owner_id)
     select id, '22222222-2222-2222-2222-222222222222'
       from public.items where canonical_url = 'https://www.youtube.com/watch?v=abc' $$,
  '23503', null,
  'a job must belong to the same owner as its item'
);

set local role authenticated;
set local request.jwt.claims to '{"sub": "11111111-1111-1111-1111-111111111111", "role": "authenticated"}';

select isnt_empty(
  $$ select id from public.jobs $$,
  'the owner can see their own jobs'
);

set local request.jwt.claims to '{"sub": "22222222-2222-2222-2222-222222222222", "role": "authenticated"}';

select is_empty(
  $$ select id from public.jobs $$,
  'another account cannot see the owner''s jobs'
);

select * from finish();
rollback;
