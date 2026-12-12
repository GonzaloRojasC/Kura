-- capture_item: saves a link and enqueues its processing job atomically,
-- or returns the existing item when the canonical URL was already saved.
begin;
create extension if not exists pgtap with schema extensions;

select plan(10);

select has_function(
  'public', 'capture_item', array['uuid', 'text', 'text', 'text', 'text'],
  'capture_item exists'
);

-- Only the server (service role) may call it: it trusts the owner id it gets.
select ok(
  not has_function_privilege('anon', 'public.capture_item(uuid, text, text, text, text)', 'execute'),
  'anonymous visitors cannot call capture_item'
);
select ok(
  not has_function_privilege('authenticated', 'public.capture_item(uuid, text, text, text, text)', 'execute'),
  'signed-in users cannot call capture_item directly'
);
select ok(
  has_function_privilege('service_role', 'public.capture_item(uuid, text, text, text, text)', 'execute'),
  'the service role can call capture_item'
);

insert into auth.users (id, email, aud, role) values
  ('11111111-1111-1111-1111-111111111111', 'owner@kura.test', 'authenticated', 'authenticated'),
  ('22222222-2222-2222-2222-222222222222', 'other@kura.test', 'authenticated', 'authenticated');

create temporary table first_capture as
select * from public.capture_item(
  '11111111-1111-1111-1111-111111111111',
  'https://youtu.be/abc?si=one',
  'https://www.youtube.com/watch?v=abc',
  'youtube',
  'android'
);

select is(
  (select duplicate from first_capture),
  false,
  'a new link is not reported as a duplicate'
);

select is(
  (select item_status from first_capture),
  'pending',
  'a new link starts as pending'
);

select is(
  (select count(*)::int from public.jobs j
     join first_capture f on f.item_id = j.item_id
    where j.status = 'queued'),
  1,
  'a new link enqueues exactly one job'
);

create temporary table second_capture as
select * from public.capture_item(
  '11111111-1111-1111-1111-111111111111',
  'https://m.youtube.com/watch?v=abc',
  'https://www.youtube.com/watch?v=abc',
  'youtube',
  'web'
);

select results_eq(
  $$ select item_id, duplicate from second_capture $$,
  $$ select item_id, true from first_capture $$,
  'saving the same canonical URL again returns the existing item as a duplicate'
);

select is(
  (select count(*)::int from public.jobs j join first_capture f on f.item_id = j.item_id),
  1,
  'a duplicate does not enqueue another job'
);

select is(
  (select duplicate from public.capture_item(
     '22222222-2222-2222-2222-222222222222',
     'https://www.youtube.com/watch?v=abc',
     'https://www.youtube.com/watch?v=abc',
     'youtube',
     'web')),
  false,
  'duplicates are detected per owner'
);

select * from finish();
rollback;
