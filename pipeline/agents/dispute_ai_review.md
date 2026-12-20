# dispute_ai_review: AI first-pass review of disputes (OFF)

**Job:** Read each new pending attendance dispute with what the system shows for that day and reject only the clearly wrong ones, with the reason written in the note.
**Code:** `../../dispute_ai_review.py` (uses the `claude` CLI); job `dispute_ai_review` in `../hrpipe/config.py`
**Schedule (UTC):** 04:30, 07:30, 10:30, 13:30. **`enabled=False`: switched OFF on the owner's instruction (27 Nov 2026).** Auto-rejection also needs `DISPUTE_AUTO_REJECT_ENABLED`, which is unset.
**Uses a model:** yes (one dispute at a time). Cost only if switched on.

## Rules & failure behaviour
- It never approves anything; anything unsure stays for a person. Each dispute is reviewed once (ids remembered).
- While off, the first-pass advice still appears to reviewers through the console hint; only the automatic rejection is off.
- To resume: set `enabled=True` in config and set the environment flag, then run `--dry-run` first.
