# Problems Agent

Resolves problems Laki and Nimit report on the console's Problems page (`/admin/problems`). Charter: `AGENT.md`.
Runner: `problem_agent.py` (stdlib). Read-only live data helper for the model: `hr_read.py`.

| Outcome | What happens |
| --- | --- |
| answered | Explanation / how-to written back, problem closed |
| fixed | Code fix committed, verified (tests, lint, build), pushed to `main`, deploy confirmed via `/api/health` commit, every CTC compared with the pre-push snapshot, problem closed |
| needs_person | Kept open with the reason; one alert (email/WhatsApp via pipeline alerts) |
| salary drop after deploy | Automatic `git revert` + push, alert, needs_person |

Guards in code: blocked paths (sql/, migrations, vercel.json, .env, package/lock files, pipeline/, problem_agent/, api/),
400-line diff cap, 2 problems per run, 2 attempts per problem, 15 model runs/day, $8 per problem, no MCP, no git writes by the model.
Reporter's "Still not fixed" re-queues the problem with their note.

Run state and logs: `/var/lib/jade-hr-problem-agent/runs/<id>-<time>/` (prompt, answer, patch, verify). Log: `/var/log/jade-hr-problem-agent.log`.
Salary snapshots: `/root/salary-snapshots/problem-agent/`.

    python3 problem_agent/problem_agent.py --dry-run            # investigate, never push or write
    python3 problem_agent/problem_agent.py --only <problem-id>
    python3 -m pytest problem_agent/tests -q

Install: `cp problem_agent/systemd/* /etc/systemd/system/ && systemctl daemon-reload && systemctl enable --now jade-hr-problem-agent.timer`
Stop: `systemctl disable --now jade-hr-problem-agent.timer`
