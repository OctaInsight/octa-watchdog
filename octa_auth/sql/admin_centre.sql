-- Octa admin centre (Octa_projects database). Applied 3 Dec 2026.
--
-- One inbox for every request that needs an Octa admin, from every Octa app:
--   public."User_admin_actions"  one row per request; status open -> done / dismissed.
-- Rows are filled automatically by triggers on the apps' own tables (no app code needed), and a future app can
-- file its own requests with public.octa_user_admin_request(token, app, kind, title, details, ref).
-- Admins read and handle everything through public.octa_user_admin(token, {action: ...}):
--   inbox, access_table, set_access, set_status, close_action, list_requests, list_users (older apps).
--
-- To add a new source of requests for a future app, either call octa_user_admin_request from the app, or add a
-- trigger like the ones below that calls public.octa_admin_sync(...).

create table if not exists public."User_admin_actions" (
    id          bigint generated always as identity primary key,
    app_id      text not null,                 -- User_apps.id, or 'octa' for the Octa account itself
    kind        text not null,                 -- app_access, account, mooc_role, mooc_teacher, igneo_delete, igneo_dataset, …
    source      text not null,                 -- table or 'app:<id>' that the request comes from
    source_id   text not null,                 -- the request's id in that source
    title       text not null,
    details     text not null default '',
    user_id     uuid,                          -- who asked (User_accounts.id)
    status      text not null default 'open' check (status in ('open', 'done', 'dismissed')),
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now(),
    handled_by  uuid,
    handled_at  timestamptz,
    unique (source, source_id)
);
comment on table public."User_admin_actions" is
  'Octa admin centre: every request from any Octa app that needs an admin (open -> done/dismissed). Filled by triggers and by octa_user_admin_request.';
create index if not exists "User_admin_actions_open_idx" on public."User_admin_actions"(status) where status = 'open';
alter table public."User_admin_actions" enable row level security;
revoke all on table public."User_admin_actions" from anon, authenticated;

-- Open (p_open = true) or close a request. Re-opening a closed one moves it back to the inbox.
create or replace function public.octa_admin_sync(p_source text, p_source_id text, p_open boolean, p_app text,
                                                  p_kind text, p_title text, p_details text, p_user uuid)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if p_open then
    insert into public."User_admin_actions"(app_id, kind, source, source_id, title, details, user_id)
    values (p_app, p_kind, p_source, p_source_id, left(coalesce(p_title, ''), 300), left(coalesce(p_details, ''), 2000), p_user)
    on conflict (source, source_id) do update
      set status = 'open', title = excluded.title, details = excluded.details, app_id = excluded.app_id,
          kind = excluded.kind, user_id = excluded.user_id, updated_at = now(), handled_by = null, handled_at = null;
  else
    update public."User_admin_actions" set status = 'done', updated_at = now(), handled_at = now()
    where source = p_source and source_id = p_source_id and status = 'open';
  end if;
end $$;
revoke all on function public.octa_admin_sync(text, text, boolean, text, text, text, text, uuid) from public, anon, authenticated;

-- ------------------------------------------------------------------------------------------ triggers
create or replace function public.octa_admin_trg_access() returns trigger
language plpgsql security definer set search_path = '' as $$
declare r record := coalesce(new, old); app text;
begin
  select name into app from public."User_apps" where id = r.app_id;
  perform public.octa_admin_sync('User_app_access', r.user_id::text || ':' || r.app_id,
            tg_op <> 'DELETE' and new.status = 'requested', r.app_id, 'app_access',
            'Access to ' || coalesce(app, r.app_id), '', r.user_id);
  return null;
end $$;
drop trigger if exists octa_admin_access on public."User_app_access";
create trigger octa_admin_access after insert or update of status or delete on public."User_app_access"
  for each row execute function public.octa_admin_trg_access();

create or replace function public.octa_admin_trg_account() returns trigger
language plpgsql security definer set search_path = '' as $$
declare r record := coalesce(new, old);
begin
  perform public.octa_admin_sync('User_accounts', r.id::text, tg_op <> 'DELETE' and new.status = 'pending', 'octa',
            'account', 'New Octa account waiting for approval', coalesce('Registered from ' || r.registered_from, ''), r.id);
  return null;
end $$;
drop trigger if exists octa_admin_account on public."User_accounts";
create trigger octa_admin_account after insert or update of status or delete on public."User_accounts"
  for each row execute function public.octa_admin_trg_account();

create or replace function public.octa_admin_trg_mooc_request() returns trigger
language plpgsql security definer set search_path = '' as $$
declare r record := coalesce(new, old); course text;
begin
  select title into course from public."Mooc_courses" where id = r.course_id;
  perform public.octa_admin_sync('Mooc_requests', r.id::text, tg_op <> 'DELETE' and new.status = 'pending', 'octa_mooc',
            'mooc_role', 'Wants to be ' || case when r.role = 'admin' then 'course admin' else 'teacher' end
            || coalesce(' of “' || course || '”', ''), coalesce(r.message, ''), r.user_id);
  return null;
end $$;
drop trigger if exists octa_admin_mooc_request on public."Mooc_requests";
create trigger octa_admin_mooc_request after insert or update of status or delete on public."Mooc_requests"
  for each row execute function public.octa_admin_trg_mooc_request();

create or replace function public.octa_admin_trg_mooc_people() returns trigger
language plpgsql security definer set search_path = '' as $$
declare r record := coalesce(new, old);
begin
  perform public.octa_admin_sync('Mooc_people', r.user_id::text || ':' || r.kind,
            tg_op <> 'DELETE' and new.kind = 'teacher' and new.status = 'pending', 'octa_mooc', 'mooc_teacher',
            'Registered as MOOC teacher, waiting for approval', coalesce(r.headline, ''), r.user_id);
  return null;
end $$;
drop trigger if exists octa_admin_mooc_people on public."Mooc_people";
create trigger octa_admin_mooc_people after insert or update of status, kind or delete on public."Mooc_people"
  for each row execute function public.octa_admin_trg_mooc_people();

create or replace function public.octa_admin_trg_igneo_delete() returns trigger
language plpgsql security definer set search_path = '' as $$
declare r record := coalesce(new, old);
begin
  perform public.octa_admin_sync('IgneoSuite_delete_requests', r.id::text, tg_op <> 'DELETE' and new.status = 'pending',
            'igneosuite', 'igneo_delete', 'Delete the project “' || coalesce(r.title, '?') || '”'
            || coalesce(' (' || r.n_samples || ' samples)', ''), coalesce(r.reason, ''), r.requested_by);
  return null;
end $$;
drop trigger if exists octa_admin_igneo_delete on public."IgneoSuite_delete_requests";
create trigger octa_admin_igneo_delete after insert or update of status or delete on public."IgneoSuite_delete_requests"
  for each row execute function public.octa_admin_trg_igneo_delete();

create or replace function public.octa_admin_trg_igneo_dataset() returns trigger
language plpgsql security definer set search_path = '' as $$
declare r record := coalesce(new, old);
begin
  perform public.octa_admin_sync('IgneoSuite_datasets', r.id::text, tg_op <> 'DELETE' and new.status = 'submitted',
            'igneosuite', 'igneo_dataset', 'Dataset to review for the IgneoSuite compilation: “' || coalesce(r.title, '?') || '”',
            concat_ws(' · ', r.author_name, r.affiliation, r.n_samples || ' samples', r.licence), coalesce(r.octa_user_id, r.user_id));
  return null;
end $$;
drop trigger if exists octa_admin_igneo_dataset on public."IgneoSuite_datasets";
create trigger octa_admin_igneo_dataset after insert or update of status or delete on public."IgneoSuite_datasets"
  for each row execute function public.octa_admin_trg_igneo_dataset();

-- Fill the inbox with what is already waiting.
select public.octa_admin_sync('User_app_access', a.user_id::text || ':' || a.app_id, true, a.app_id, 'app_access',
                              'Access to ' || coalesce(x.name, a.app_id), '', a.user_id)
from public."User_app_access" a left join public."User_apps" x on x.id = a.app_id where a.status = 'requested';
select public.octa_admin_sync('User_accounts', id::text, true, 'octa', 'account', 'New Octa account waiting for approval',
                              coalesce('Registered from ' || registered_from, ''), id)
from public."User_accounts" where status = 'pending';
select public.octa_admin_sync('Mooc_requests', r.id::text, true, 'octa_mooc', 'mooc_role',
                              'Wants to be ' || case when r.role = 'admin' then 'course admin' else 'teacher' end
                              || coalesce(' of “' || c.title || '”', ''), coalesce(r.message, ''), r.user_id)
from public."Mooc_requests" r left join public."Mooc_courses" c on c.id = r.course_id where r.status = 'pending';
select public.octa_admin_sync('Mooc_people', user_id::text || ':' || kind, true, 'octa_mooc', 'mooc_teacher',
                              'Registered as MOOC teacher, waiting for approval', coalesce(headline, ''), user_id)
from public."Mooc_people" where kind = 'teacher' and status = 'pending';
select public.octa_admin_sync('IgneoSuite_delete_requests', id::text, true, 'igneosuite', 'igneo_delete',
                              'Delete the project “' || coalesce(title, '?') || '”', coalesce(reason, ''), requested_by)
from public."IgneoSuite_delete_requests" where status = 'pending';
select public.octa_admin_sync('IgneoSuite_datasets', id::text, true, 'igneosuite', 'igneo_dataset',
                              'Dataset to review for the IgneoSuite compilation: “' || coalesce(title, '?') || '”',
                              concat_ws(' · ', author_name, affiliation, n_samples || ' samples', licence), coalesce(octa_user_id, user_id))
from public."IgneoSuite_datasets" where status = 'submitted';

-- ------------------------------------------------------------------------------------------ for future apps
-- Any signed-in user can file a request for an app (e.g. "please approve my project"). ref = the request's id in
-- the app, so filing it again updates the same row. An admin (or the app, with an admin's token) can close it with
-- octa_user_admin_resolve, or it is closed from the admin centre.
create or replace function public.octa_user_admin_request(p_token text, p_app text, p_kind text, p_title text,
                                                          p_details text default '', p_ref text default null)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare me uuid := public.octa_user_from_session(p_token);
begin
  if me is null then return jsonb_build_object('ok', false, 'error', 'Please log in first.'); end if;
  if not exists (select 1 from public."User_apps" where id = p_app) then
    return jsonb_build_object('ok', false, 'error', 'Unknown app.');
  end if;
  perform public.octa_admin_sync('app:' || p_app, coalesce(nullif(p_ref, ''), gen_random_uuid()::text), true, p_app,
                                 coalesce(nullif(p_kind, ''), 'request'), p_title, p_details, me);
  return jsonb_build_object('ok', true);
end $$;
grant execute on function public.octa_user_admin_request(text, text, text, text, text, text) to anon, authenticated;

create or replace function public.octa_user_admin_resolve(p_token text, p_app text, p_ref text)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare me uuid;
begin
  select s.user_id into me from public."User_sessions" s join public."User_accounts" a on a.id = s.user_id
  where s.token_hash = public.octa_user_hash(coalesce(p_token, '')) and s.expires_at > now() and a.role = 'admin';
  if me is null then return jsonb_build_object('ok', false, 'error', 'Admins only.'); end if;
  update public."User_admin_actions" set status = 'done', handled_by = me, handled_at = now(), updated_at = now()
  where source = 'app:' || p_app and source_id = p_ref and status = 'open';
  return jsonb_build_object('ok', true);
end $$;
grant execute on function public.octa_user_admin_resolve(text, text, text) to anon, authenticated;

-- ------------------------------------------------------------------------------------------ admin API
create or replace function public.octa_user_admin(p_token text, p jsonb)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare me uuid; target uuid := nullif(p->>'user_id', '')::uuid;
begin
  select s.user_id into me from public."User_sessions" s join public."User_accounts" a on a.id = s.user_id
  where s.token_hash = public.octa_user_hash(coalesce(p_token, '')) and s.expires_at > now() and a.role = 'admin';
  if me is null then return jsonb_build_object('ok', false, 'error', 'Admins only.'); end if;

  if p->>'action' = 'inbox' then
    return jsonb_build_object('ok', true, 'items', coalesce((
      select jsonb_agg(jsonb_build_object(
               'id', x.id, 'app_id', x.app_id, 'app', coalesce(ap.name, case when x.app_id = 'octa' then 'Octa account' else x.app_id end),
               'app_icon', coalesce(ap.icon, '🔷'), 'app_url', coalesce(ap.url, ''), 'kind', x.kind, 'title', x.title,
               'details', x.details, 'since', x.created_at, 'user_id', x.user_id, 'email', u.email, 'username', u.username,
               'name', concat_ws(' ', u.first_name, u.last_name), 'affiliation', u.affiliation)
             order by x.created_at)
      from public."User_admin_actions" x left join public."User_apps" ap on ap.id = x.app_id
      left join public."User_accounts" u on u.id = x.user_id
      where x.status = 'open'), '[]'::jsonb));
  elsif p->>'action' = 'access_table' then
    return jsonb_build_object('ok', true,
      'apps', coalesce((select jsonb_agg(jsonb_build_object('id', id, 'name', name, 'icon', icon, 'access_mode', access_mode,
                                                            'status', status, 'group', group_label, 'family', family)
                                         order by family, sort_order) from public."User_apps" where status <> 'retired'), '[]'::jsonb),
      'users', coalesce((select jsonb_agg(jsonb_build_object('user_id', a.id, 'email', a.email, 'username', a.username,
                                          'name', concat_ws(' ', a.first_name, a.last_name), 'affiliation', a.affiliation,
                                          'country', a.country, 'status', a.status, 'role', a.role,
                                          'created_at', a.created_at, 'last_login_at', a.last_login_at) order by a.created_at desc)
                         from public."User_accounts" a), '[]'::jsonb),
      'access', coalesce((select jsonb_agg(jsonb_build_object('user_id', user_id, 'app_id', app_id, 'status', status,
                                                              'updated_at', updated_at))
                          from public."User_app_access"), '[]'::jsonb));
  elsif p->>'action' = 'close_action' then
    update public."User_admin_actions"
       set status = case when p->>'status' = 'dismissed' then 'dismissed' else 'done' end,
           handled_by = me, handled_at = now(), updated_at = now()
     where id = (p->>'id')::bigint;
    return jsonb_build_object('ok', true);
  elsif p->>'action' = 'list_requests' then
    return jsonb_build_object('ok', true, 'requests', coalesce((
      select jsonb_agg(jsonb_build_object('user_id', a.id, 'email', a.email, 'name', concat_ws(' ', a.first_name, a.last_name),
                                          'affiliation', a.affiliation, 'app_id', r.app_id, 'app', x.name, 'since', r.updated_at)
                       order by r.updated_at)
      from public."User_app_access" r join public."User_accounts" a on a.id = r.user_id join public."User_apps" x on x.id = r.app_id
      where r.status = 'requested'), '[]'::jsonb));
  elsif p->>'action' = 'list_users' then
    return jsonb_build_object('ok', true, 'users', coalesce((
      select jsonb_agg(jsonb_build_object('user_id', a.id, 'email', a.email, 'username', a.username,
                                          'name', concat_ws(' ', a.first_name, a.last_name), 'affiliation', a.affiliation,
                                          'status', a.status, 'role', a.role, 'last_login_at', a.last_login_at,
                                          'apps', public.octa_user_public(a.id)->'apps') order by a.created_at desc)
      from public."User_accounts" a), '[]'::jsonb));
  elsif p->>'action' = 'set_access' then
    if p->>'status' not in ('granted', 'requested', 'revoked') then return jsonb_build_object('ok', false, 'error', 'bad status'); end if;
    insert into public."User_app_access"(user_id, app_id, status, updated_by) values (target, p->>'app_id', p->>'status', me)
    on conflict (user_id, app_id) do update set status = excluded.status, updated_at = now(), updated_by = me;
    update public."User_admin_actions" set handled_by = me where source = 'User_app_access'
      and source_id = target::text || ':' || (p->>'app_id') and handled_by is null and status <> 'open';
    return jsonb_build_object('ok', true);
  elsif p->>'action' = 'set_status' then
    if p->>'status' not in ('active', 'pending', 'suspended') then return jsonb_build_object('ok', false, 'error', 'bad status'); end if;
    if target = me and p->>'status' <> 'active' then
      return jsonb_build_object('ok', false, 'error', 'You cannot suspend your own account.');
    end if;
    update public."User_accounts" set status = p->>'status', updated_at = now() where id = target;
    if p->>'status' = 'suspended' then delete from public."User_sessions" where user_id = target; end if;
    update public."User_admin_actions" set handled_by = me where source = 'User_accounts'
      and source_id = target::text and handled_by is null and status <> 'open';
    return jsonb_build_object('ok', true);
  end if;
  return jsonb_build_object('ok', false, 'error', 'unknown action');
end $$;
