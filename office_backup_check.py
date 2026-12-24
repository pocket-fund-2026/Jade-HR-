"""Daily proof that the office HR backup reached this server and can be restored.

The office server pushes db-*.sql.gz and files-*.tgz into INCOMING (a key that can only store backups). This job moves them to a
root-only STORE, restores the newest database into a throwaway container, compares it with minimum sizes, and deletes old copies.
Never touches the live database. Exit code != 0 makes the pipeline alert."""
import glob
import os
import re
import shutil
import subprocess
import sys
import time
import uuid

INCOMING = "/var/backups/jade-hr-office-incoming"
STORE = "/var/backups/jade-hr-office"
KEEP = {"db": 30, "files": 3}
MAX_AGE_H = 26
MINIMUM = {"hr_employees": 300, "hr_biometric_punches": 300000, "hr_attendance_disputes": 1000, "hr_leave_ledger": 1800}
MIN_TABLES = 67
ROLES = ("anon", "authenticated", "service_role", "authenticator", "supabase_storage_admin", "supabase_admin", "supabase_auth_admin")
NAME = re.compile(r"^(db|files)-(\d{8}-\d{4})\.(sql\.gz|tgz)$")


def newest(kind, folder=STORE):
    found = sorted(f for f in os.listdir(folder) if (m := NAME.match(f)) and m[1] == kind)
    return os.path.join(folder, found[-1]) if found else None


def age_hours(path, now=None):
    """Age from the time in the file name (UTC), so moving a file cannot make it look fresh."""
    import calendar
    made = calendar.timegm(time.strptime(NAME.match(os.path.basename(path))[2], "%Y%m%d-%H%M"))
    return ((now or time.time()) - made) / 3600


def to_delete(names, keep=KEEP):
    out = []
    for kind, n in keep.items():
        out += sorted(f for f in names if (m := NAME.match(f)) and m[1] == kind)[:-n]
    return out


def judge(counts, tables):
    bad = [f"{t} has {counts.get(t, 0)} rows (expected at least {n})" for t, n in MINIMUM.items() if counts.get(t, 0) < n]
    return bad + ([f"only {tables} tables (expected {MIN_TABLES})"] if tables < MIN_TABLES else [])


def restore_counts(path):
    box = f"hr-backup-check-{uuid.uuid4().hex[:8]}"
    run = lambda *a, **k: subprocess.run(["docker", *a], capture_output=True, text=True, timeout=240, **k)  # noqa: E731
    started = run("run", "-d", "--rm", "--network", "none", "--name", box, "-e", "POSTGRES_PASSWORD=" + uuid.uuid4().hex, "postgres:17-alpine")
    if started.returncode:
        raise RuntimeError("could not start the test database: " + started.stderr[:200])
    try:
        psql = ["exec", "-i", box, "psql", "-h", "127.0.0.1", "-U", "postgres", "-d", "postgres", "-X"]
        for _ in range(60):
            if run(*psql, "-c", "select 1").returncode == 0:
                break
            time.sleep(1)
        run(*psql, "-c", "drop schema public cascade; " + "".join(f"create role {r};" for r in ROLES))
        unzip = subprocess.Popen(["gunzip", "-c", path], stdout=subprocess.PIPE)
        res = subprocess.run(["docker", *psql, "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction"], stdin=unzip.stdout,
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=300)
        unzip.stdout.close()
        if unzip.wait() or res.returncode:
            raise RuntimeError("restore failed: " + res.stderr[-300:])
        q = "union all ".join(f"select '{t}', count(*) from public.{t} " for t in MINIMUM)
        q += "union all select 'tables', count(*) from pg_tables where schemaname='public'"
        out = run(*psql, "-At", "-F", "=", "-v", "ON_ERROR_STOP=1", "-c", q)
        if out.returncode:
            raise RuntimeError("count failed: " + out.stderr[:200])
        counts = {k: int(v) for k, v in (ln.split("=") for ln in out.stdout.split())}
        return counts, counts.pop("tables")
    finally:
        run("rm", "-f", "-v", box)


def main():
    for f in os.listdir(INCOMING):
        p = os.path.join(INCOMING, f)
        if NAME.match(f) and os.path.isfile(p) and not os.path.islink(p):
            shutil.move(p, os.path.join(STORE, f))
            os.chown(os.path.join(STORE, f), 0, 0)
            os.chmod(os.path.join(STORE, f), 0o600)
    problems = []
    for kind in ("db", "files"):
        p = newest(kind)
        if not p or age_hours(p) > MAX_AGE_H:
            problems.append(f"no {kind} backup from the office in the last {MAX_AGE_H} h (newest: {os.path.basename(p) if p else 'none'})")
    db, files = newest("db"), newest("files")
    if db:
        try:
            counts, tables = restore_counts(db)
            problems += judge(counts, tables)
            print(f"restored {os.path.basename(db)}: {tables} tables, {counts}")
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            problems.append(f"{os.path.basename(db)} could not be restored: {e}")
    if files:
        lst = subprocess.run(["tar", "tzf", files], capture_output=True, text=True, timeout=240)
        n = sum(1 for x in lst.stdout.splitlines() if not x.endswith("/"))
        print(f"{os.path.basename(files)}: {n} files")
        if lst.returncode or n == 0:
            problems.append("the uploaded-files backup is unreadable or empty")
    if problems:
        print("office_backup_check: PROBLEM " + "; ".join(problems))
        return 1
    for f in to_delete(os.listdir(STORE)):  # only after a good check, so a bad day never removes good copies
        os.remove(os.path.join(STORE, f))
    print(f"office_backup_check: OK, {len(glob.glob(STORE + '/db-*'))} database and {len(glob.glob(STORE + '/files-*'))} file copies kept")
    return 0


if __name__ == "__main__":
    sys.exit(main())
