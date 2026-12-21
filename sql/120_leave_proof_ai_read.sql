-- What the AI read from a leave proof screenshot (WhatsApp approval chat, medical paper, ...). Advice for the approver only.
-- ai_read = {"kind":"chat|document|clock|other","summary":"...","people":[...],"approved":true|false|null,"date":..,"time":..,"confidence":0-1,"note":".."}
-- Idempotent. Leave works without it; the proof is just not read until this is applied.
alter table hr_leave_requests add column if not exists ai_read jsonb;
alter table hr_leave_requests add column if not exists ai_read_at timestamptz;
