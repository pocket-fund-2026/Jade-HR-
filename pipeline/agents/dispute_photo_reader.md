# dispute_photo_reader

**Does:** reads the time shown in photos attached to pending attendance disputes (phone screen, timestamp overlay, CCTV frame) and saves it on the photo. The console shows "AI read of photo: shows 10:42, close to the claimed in time" (or a red "differs") beside the photo.
**Never:** approves, rejects, or edits attendance. Advice only; the employee never sees it.
**Uses a model** (Claude Haiku through the `claude` CLI, Read tool only, one photo at a time, at most 15 per run, each photo read once). The only AI job in the pipeline that is on.
**Slots:** 04:40, 07:40, 10:40, 13:40 UTC. **Code:** `dispute_photo_reader.py`; backend `GET /api/disputes/ai-photo-queue`, `POST /api/disputes/attachments/{id}/ai-read`, `backend/dispute_photo.py`.
**Needs:** sql/116 applied (until then the queue is empty and nothing happens).
