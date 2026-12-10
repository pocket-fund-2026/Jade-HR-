# deploy_salary_watch: salary check after every deploy

**Job:** Notice when `/api/health` reports a new commit (anyone's deploy) and compare every employee's monthly CTC with the last stored snapshot. Any drop or vanished salary raises one alert. Read-only: changes nothing in the HR system.
**Code:** `../../deploy_salary_watch.py`; job `deploy_salary_watch`; state `/var/lib/jade-hr-pipeline/deploy_watch.json`
**Schedule (UTC):** every 5 minutes (window 4 min)
**Console API:** `GET /api/health`, `GET /api/reports/ctc-as-per-salary`
**Cost:** none (code only).

## Rules & failure behaviour
- On a drop the stored baseline is kept (not overwritten with the bad values), so the evidence survives until a person looks.
- While the commit is unchanged the baseline refreshes every 6 h, so deliberate HR edits never alarm the next deploy.
- It never restores salaries. Restore from `/root/salary-snapshots` and log it in the salary worklog.
