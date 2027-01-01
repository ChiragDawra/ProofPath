-- ProofPath schema. See docs/04-system-design.md, section 7.

create table journeys (
  id               uuid primary key default gen_random_uuid(),
  token_hash       text not null unique,
  github_username  text not null,
  role             text not null check (role in ('cloud_devops', 'sde', 'ai_ml', 'custom')),
  role_title       text not null,
  hours_per_week   int not null check (hours_per_week between 1 and 60),
  deadline         date not null,
  resume_text      text not null,
  stage            text not null default 'created'
                   check (stage in ('created', 'profiled', 'scored', 'planned')),
  model_calls      int not null default 0,
  -- A lock that expires by itself, so a crashed request cannot block the user for good.
  busy_until       timestamptz,
  last_scanned_at  timestamptz,
  created_at       timestamptz not null default now()
);
create index journeys_created_at on journeys (created_at);

create table requirements (
  journey_id   uuid not null references journeys on delete cascade,
  skill_id     text not null,
  name         text not null,
  level        text not null check (level in ('required', 'preferred')),
  mentions     int not null check (mentions >= 1),
  weight       numeric(4, 2) not null check (weight > 0),
  primary key (journey_id, skill_id)
);

create table skills (
  journey_id   uuid not null references journeys on delete cascade,
  skill_id     text not null,
  name         text not null,
  status       text not null check (status in ('proven', 'claimed', 'missing')),
  confidence   numeric(3, 2) not null check (confidence between 0 and 1),
  primary key (journey_id, skill_id)
);

create table evidence (
  journey_id       uuid not null references journeys on delete cascade,
  id               text not null,
  skill_id         text not null,
  kind             text not null check (kind in ('repo_file', 'resume_line', 'jd_line', 'quiz_answer')),
  source           text not null check (source in ('rule', 'model')),
  repo             text,
  path             text,
  label            text not null,
  url              text,
  quote            text not null,
  accepted         boolean not null,
  rejected_reason  text,
  authored_at      timestamptz,
  usage_confirmed  boolean not null default false,
  created_at       timestamptz not null default now(),
  primary key (journey_id, id),
  foreign key (journey_id, skill_id) references skills on delete cascade deferrable initially deferred,
  -- Repo evidence must link to a file at a fixed commit.
  check (kind <> 'repo_file' or (
    repo is not null and path is not null and url is not null and url ~ '^https://github\.com/[^/]+/[^/]+/blob/[0-9a-f]{40}/'
  )),
  check (accepted or rejected_reason is not null)
);
create index evidence_skill on evidence (journey_id, skill_id);

-- The central rule: no skill is Proven without accepted repo evidence. The application already
-- follows it. This makes the database refuse a commit that breaks it.
create function check_proven_has_evidence() returns trigger
language plpgsql set search_path = public, pg_temp as $$
declare
  jid uuid := coalesce(new.journey_id, old.journey_id);
  sid text := coalesce(new.skill_id, old.skill_id);
begin
  if exists (
    select 1 from skills s
    where s.journey_id = jid and s.skill_id = sid and s.status = 'proven'
      and not exists (
        select 1 from evidence e
        where e.journey_id = jid and e.skill_id = sid and e.kind = 'repo_file' and e.accepted
      )
  ) then
    raise exception 'skill % is proven without accepted repo evidence', sid
      using errcode = 'check_violation';
  end if;
  return null;
end $$;

create constraint trigger skills_proven_rule
  after insert or update on skills deferrable initially deferred
  for each row execute function check_proven_has_evidence();
create constraint trigger evidence_proven_rule
  after update or delete on evidence deferrable initially deferred
  for each row execute function check_proven_has_evidence();

create table struggles (
  journey_id  uuid not null references journeys on delete cascade,
  skill_id    text not null,
  concept     text not null,
  added_at    timestamptz not null default now(),
  cleared_at  timestamptz,
  primary key (journey_id, skill_id, concept)
);

create table plans (
  journey_id  uuid not null references journeys on delete cascade,
  version     int not null,
  plan        jsonb not null,
  created_at  timestamptz not null default now(),
  primary key (journey_id, version)
);

create table quizzes (
  id            text primary key,
  journey_id    uuid not null references journeys on delete cascade,
  objective_id  text not null,
  skill_id      text not null,
  questions     jsonb not null,  -- includes correct answers, never returned before grading
  created_at    timestamptz not null default now()
);
create index quizzes_journey on quizzes (journey_id);

create table quiz_attempts (
  quiz_id     text primary key references quizzes on delete cascade,  -- one attempt per quiz
  journey_id  uuid not null references journeys on delete cascade,
  answers     jsonb not null,
  result      jsonb not null,
  score       int not null,
  total       int not null,
  created_at  timestamptz not null default now()
);
create index quiz_attempts_journey on quiz_attempts (journey_id);

create table scans (
  id                bigint generated always as identity primary key,
  journey_id        uuid not null references journeys on delete cascade,
  kind              text not null check (kind in ('full', 'rescan')),
  repos             jsonb not null,  -- name -> pushed_at, language, description
  repos_checked     int not null,
  repos_changed     int not null,
  readiness         int,
  created_at        timestamptz not null default now()
);
create index scans_journey on scans (journey_id, id desc);

create table events (
  id          bigint generated always as identity primary key,
  journey_id  uuid not null references journeys on delete cascade,
  type        text not null,
  data        jsonb not null default '{}',
  created_at  timestamptz not null default now()
);
create index events_journey on events (journey_id, id desc);

-- Counts model calls across all users. Not tied to a journey, so deleting one cannot reset it.
create table model_usage (
  day    date primary key,
  calls  int not null default 0
);

-- Supabase exposes the public schema over its own API. With row-level security on and no
-- policies, that API returns nothing. The backend connects as the table owner.
do $$
declare t text;
begin
  foreach t in array array['journeys', 'requirements', 'skills', 'evidence', 'struggles', 'plans',
                           'quizzes', 'quiz_attempts', 'scans', 'events', 'model_usage']
  loop
    execute format('alter table %I enable row level security', t);
  end loop;
end $$;
