# Which parts of JADE HRMS are AI, and which are plain rules

Written 2026-12-20 for Laki, from reading the code (not from memory).

## Everything that touches pay is plain code. No AI.
These are fixed rules written in Python. The same punches always give the same answer, and a person can read the rule.
- Attendance day status (present, half day, absent, leave, weekly off, holiday): `backend/payroll.py`
- Late marks, late policy v3, yellow/red cards, Attendance Improvement Plan: `payroll.py`, `routers/late_policy.py`
- Overtime and who is OT-eligible; comp-off earning (weekly off, holiday, past midnight); stay-back grace: `payroll.py`
- Leave balances, Paid Leave ledger, confirmation and accrual: `backend/pl_engine.py`
- Salary, PF, ESIC, bonus, payslips, arrears: `payroll.py`, `routers/payroll.py`
- Dispute rules (50-character reason, proof kind, leave outcome checks): `backend/dispute_rules.py`
- Dispute "could be approved" suggestion on leave disputes: `backend/dispute_auto.py` (rules only, advice only)
- Org chart, offer letter tracker, onboarding, shift hours read from an offer letter: rules and text matching
- Biometric pull, roster sync, digests, health checks, stale-punch watch: `pipeline/`, `ops_healer.py` (code only)
- Day-status audit: `scripts/day_status_audit.py`

## Where AI is used (four places)
| What | Model | What it can do | Status today |
| --- | --- | --- | --- |
| Dispute first-pass review (`dispute_ai_review.py`, 4 runs a day) | Claude Haiku | Reads a pending dispute and may REJECT a clearly wrong one. Never approves. | The rejection step is OFF (`DISPUTE_AUTO_REJECT_ENABLED` is not set), so every dispute waits for a person. |
| Policy assistant (`routers/assistant.py`) | Claude Sonnet | Answers staff questions from the policy page text. No access to pay or attendance changes. | On |
| Problems agent (`problem_agent/`, every 5 min) | Claude Opus | Reads problems logged by Laki/Nimit, investigates in a copy of the code and proposes a fix. | On |
| Reading the time shown in dispute photos (`dispute_photo_reader.py`, 4 runs a day) | Claude Haiku | Reads the time/date on a photo and shows reviewers whether it matches the claimed time. Advice only; employees never see it. | On |

## Rule of thumb
AI reads, explains or suggests. Code decides pay and attendance. A person approves every dispute today.
