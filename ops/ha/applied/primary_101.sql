-- Run on the OFFICE-SERVER PRIMARY (omsserver). Idempotent. Same as sql/101 plus the replication triggers on the new tables.
begin;
-- 1. Absconding: a separate process from deactivation. The person stays visible in headcount/reports as Absconded,
--    login is blocked, pending salary is held, and a case row keeps the reason and the reversal trail.
alter table hr_employees add column if not exists absconded_at timestamptz;

create table if not exists hr_abscond_cases (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references hr_employees(id) on delete cascade,
    marked_by uuid references hr_employees(id),
    marked_at timestamptz not null default now(),
    reason text not null,
    last_working_date date,
    status text not null default 'open' check (status in ('open', 'reversed')),
    reversed_by uuid references hr_employees(id),
    reversed_at timestamptz,
    reverse_reason text,
    prior_employee_status text,
    prior_salary_hold boolean,
    notices jsonb not null default '[]'::jsonb
);
create unique index if not exists hr_abscond_one_open_case on hr_abscond_cases (employee_id) where status = 'open';
alter table hr_abscond_cases enable row level security;

-- 2. Dispute evidence: any number of images plus CCTV clips, each with who/when and (images) where.
create table if not exists hr_dispute_attachments (
    id uuid primary key default gen_random_uuid(),
    dispute_id uuid not null references hr_attendance_disputes(id) on delete cascade,
    kind text not null check (kind in ('image', 'cctv')),
    path text not null,
    filename text,
    content_type text,
    uploaded_by uuid references hr_employees(id),
    uploaded_by_role text,
    taken_at timestamptz,
    latitude double precision,
    longitude double precision,
    accuracy_m double precision,
    footage_time text,
    note text,
    created_at timestamptz not null default now()
);
create index if not exists hr_dispute_attachments_dispute on hr_dispute_attachments (dispute_id);
alter table hr_dispute_attachments enable row level security;

-- 3. Selfie check-in evidence: server time, the phone's own time, where, and how that compares to the store fence.
create table if not exists hr_selfie_checkins (
    id uuid primary key default gen_random_uuid(),
    employee_id uuid not null references hr_employees(id) on delete cascade,
    employee_code text not null,
    direction text,
    server_time timestamptz not null default now(),
    device_time timestamptz,
    photo_path text not null,
    latitude double precision,
    longitude double precision,
    accuracy_m double precision,
    fence_name text,
    fence_state text,          -- verified | outside | imprecise | unconfirmed | no_location | no_fence
    distance_m double precision,
    created_at timestamptz not null default now()
);
create index if not exists hr_selfie_checkins_emp_day on hr_selfie_checkins (employee_id, server_time desc);
alter table hr_selfie_checkins enable row level security;


-- 4. Notice letters HR sends in an absconding case (same {{token}} mechanism as every letter).
insert into hr_letter_templates (letter_type, title, body) values
('absence_show_cause', 'Show-Cause Notice — Unauthorised Absence', $body$
<p class="lt-dateline"><span>Mumbai</span><span><strong>{{letter_date}}</strong></span></p>
<div class="lt-to"><span class="lt-label">To</span><strong>{{employee_name}}</strong><br>{{designation}}, {{department}}<br>Employee Code: {{employee_code}}</div>
<p class="lt-subject">Show-cause notice: unauthorised absence from {{absent_from}}</p>
<p>Dear {{employee_name}},</p>
<p>Our records show that you have been absent from work since <strong>{{absent_from}}</strong> without approved leave and without informing your reporting manager or HR.</p>
<p>You are required to report for duty and submit a written explanation within <strong>{{reply_within_days}} days</strong> of this notice. If we do not hear from you, the Company may treat your absence as abandonment of employment and proceed under its policies, including holding pending dues.</p>
<div class="lt-sign"><p>Yours sincerely,<br>For <strong>{{company_name}}</strong></p><div class="lt-sign-space"></div><p><span class="lt-sign-name"><strong>{{signatory_name}}</strong></span><br><span class="lt-sign-meta">{{signatory_title}}</span></p></div>
$body$),
('abandonment_notice', 'Notice of Abandonment of Employment', $body$
<p class="lt-dateline"><span>Mumbai</span><span><strong>{{letter_date}}</strong></span></p>
<div class="lt-to"><span class="lt-label">To</span><strong>{{employee_name}}</strong><br>{{designation}}, {{department}}<br>Employee Code: {{employee_code}}</div>
<p class="lt-subject">Notice of abandonment of employment</p>
<p>Dear {{employee_name}},</p>
<p>You have been absent from work since <strong>{{absent_from}}</strong> and have not responded to our earlier notice dated <strong>{{earlier_notice_date}}</strong>. The Company therefore records that you have abandoned your employment.</p>
<p>Your pending salary and final dues are held until the Company has completed its clearance (assets, handover and any recoveries) and will be settled as per the applicable rules. If you believe this is a mistake, contact HR in writing immediately.</p>
<div class="lt-sign"><p>Yours sincerely,<br>For <strong>{{company_name}}</strong></p><div class="lt-sign-space"></div><p><span class="lt-sign-name"><strong>{{signatory_name}}</strong></span><br><span class="lt-sign-meta">{{signatory_title}}</span></p></div>
$body$)
on conflict (letter_type) do nothing;

do $$
declare d record; stmt text; t text;
begin
  if (select count(*) from pg_trigger where tgrelid='public.hr_workflow_events'::regclass and not tgisinternal)=0 then
    raise exception 'hr_workflow_events has no triggers to copy; stop and tell Claude';
  end if;
  foreach t in array array['hr_abscond_cases','hr_dispute_attachments','hr_selfie_checkins'] loop
    for d in select tgname, pg_get_triggerdef(oid) as def from pg_trigger
             where tgrelid='public.hr_workflow_events'::regclass and not tgisinternal loop
      if exists (select 1 from pg_trigger where tgrelid=('public.'||t)::regclass and tgname=d.tgname) then continue; end if;
      stmt := regexp_replace(d.def,' ON (public\.)?hr_workflow_events ',' ON public.'||t||' ');
      if stmt=d.def then raise exception 'could not rewrite trigger %', d.tgname; end if;
      execute stmt;
    end loop;
  end loop;
end $$;
commit;
notify pgrst, 'reload schema';
