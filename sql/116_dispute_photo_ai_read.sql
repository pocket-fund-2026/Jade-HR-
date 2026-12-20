-- AI reading of the time shown in a dispute photo (advice for the reviewer only, never decides anything).
-- ai_read = {"time":"HH:MM"|null,"date":"YYYY-MM-DD"|null,"source":"phone clock|cctv overlay|wall clock|app screen|other|none","confidence":0-1,"note":"..."}
alter table hr_dispute_attachments add column if not exists ai_read jsonb;
alter table hr_dispute_attachments add column if not exists ai_read_at timestamptz;
notify pgrst, 'reload schema';
