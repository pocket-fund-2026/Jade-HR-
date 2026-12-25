"""Problems Agent runner: resolves problems Laki/Nimit report on the console's Problems page.

Every few minutes (systemd timer jade-hr-problem-agent.timer):
  1. take the oldest open problems the agent has not finished (GET /api/problems/agent-queue, service login)
  2. for each: fresh git worktree of origin/main, screenshots downloaded, Claude Code investigates with the charter in
     AGENT.md (read-only live data through hr_read.py, edits only inside the worktree, no MCP, no git writes)
  3. the runner, not the model, decides what ships:
       - blocked files / oversized diff        -> needs_person (patch kept)
       - backend tests, lint, build must pass  -> else needs_person
       - commit, rebase on origin/main, verify again, push to main (Vercel deploys)
       - wait until /api/health reports the new commit, then compare every employee's CTC with the pre-push snapshot;
         any salary that dropped -> automatic `git revert` + push, alert, needs_person
  4. the answer is written back to the problem (fixed/answered close it; needs_person keeps it open with the reason)

    python3 problem_agent.py              # one run
    python3 problem_agent.py --dry-run    # investigate and report, but never push or write to the problem
    python3 problem_agent.py --only <problem-id>
"""

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
ENV_FILE = "/etc/jade-hr-sync.env"
STATE = os.environ.get("PROBLEM_AGENT_STATE", "/var/lib/jade-hr-problem-agent")
SNAP_DIR = "/root/salary-snapshots/problem-agent"
MODEL = os.environ.get("PROBLEM_AGENT_MODEL", "claude-opus-5-5")
MAX_PER_RUN = int(os.environ.get("PROBLEM_AGENT_MAX_PER_RUN", "2"))
MAX_ATTEMPTS = int(os.environ.get("PROBLEM_AGENT_MAX_ATTEMPTS", "2"))
DAILY_CAP = int(os.environ.get("PROBLEM_AGENT_DAILY_CAP", "15"))        # model runs per UTC day
BUDGET_USD = os.environ.get("PROBLEM_AGENT_BUDGET_USD", "8")           # per problem
MODEL_TIMEOUT_S = int(os.environ.get("PROBLEM_AGENT_TIMEOUT_S", "2400"))
DEPLOY_TIMEOUT_S = int(os.environ.get("PROBLEM_AGENT_DEPLOY_TIMEOUT_S", "1200"))
APPROVAL_REQUIRED = os.environ.get("PROBLEM_AGENT_APPROVAL", "1") != "0"   # a verified fix waits for a person before it deploys
MAX_DIFF_LINES = int(os.environ.get("PROBLEM_AGENT_MAX_DIFF_LINES", "400"))

BLOCKED = (
    re.compile(r"^sql/"), re.compile(r"(^|/)migrations?/"), re.compile(r"^vercel\.json$"), re.compile(r"(^|/)\.env"),
    re.compile(r"(^|/)package(-lock)?\.json$"), re.compile(r"(^|/)(yarn\.lock|pnpm-lock\.yaml|uv\.lock)$"),
    re.compile(r"(^|/)requirements[^/]*\.txt$"), re.compile(r"^pipeline/"), re.compile(r"^problem_agent/"),
    re.compile(r"^\.github/"), re.compile(r"^api/"), re.compile(r"(^|/)pyproject\.toml$"),
    # Security-critical code and anything pytest/eslint/vite execute on load: a change here is a person's decision.
    re.compile(r"(^|/)conftest\.py$"), re.compile(r"(^|/)(pytest\.ini|setup\.cfg|tox\.ini)$"),
    re.compile(r"^backend/(auth|config|database|ha|main|initial_passwords|resilience|idempotency)\.py$"),
    re.compile(r"^backend/routers/(auth|permissions|biometric|onboarding|exit_procedure|careers[a-z_]*)\.py$"),
    re.compile(r"^frontend/(vite|eslint|postcss|tailwind)\.config\.[cm]?[jt]s$"), re.compile(r"^frontend/\.eslintrc"),
    re.compile(r"(^|/)\.(npmrc|gitignore|gitattributes)$"), re.compile(r"^\.claude/"), re.compile(r"(^|/)Dockerfile$"),
)

# Added lines that run code, touch the network or read secrets. Fine in the app's own modules (those are reviewed by the
# diff-size limit and the blocked list above) but never expected in a bug fix written from a staff report, so a hit sends
# the change to a person instead of the deploy.
SUSPICIOUS_ADDED = re.compile(
    r"(\b(os\.system|os\.popen|subprocess|eval\(|exec\(|__import__|pickle\.loads|socket\.|child_process|"
    r"JADE_HR_PASS|SERVICE_KEY|JWT_SECRET|curl |wget )|/etc/|\.ssh/)", re.I)


def suspicious_added_lines(wt: str) -> list[str]:
    """Added lines in the working tree diff that match SUSPICIOUS_ADDED (pure apart from running git; unit-tested)."""
    sh(["git", "add", "-A", "-N"], wt)
    out = sh(["git", "diff", "-U0"], wt).stdout
    return [l[1:].strip()[:160] for l in out.splitlines() if l.startswith("+") and not l.startswith("+++") and SUSPICIOUS_ADDED.search(l)]

TEST_ENV = {"PYTHONPATH": "", "SUPABASE_URL": "http://localhost/test",
            "SUPABASE_SERVICE_KEY": "test-service-key", "JWT_SECRET": "test-jwt-secret"}
ALLOWED_TOOLS = [
    "Read", "Grep", "Glob", "Edit", "Write",
    "Bash(python3 -m pytest:*)", f"Bash(python3 {HERE}/hr_read.py:*)",
    "Bash(git diff:*)", "Bash(git status:*)", "Bash(git log:*)", "Bash(git show:*)",
    "Bash(npx eslint:*)", "Bash(ls:*)",
]
# The model must never read the service login, its cached token, or other secrets, even though Read is otherwise open.
DENIED_TOOLS = [
    "Read(//etc/**)", "Read(//var/lib/jade-hr-problem-agent/read_token)", "Read(//var/lib/jade-hr-pipeline/**)", "Read(//root/.ssh/**)",
    "Read(//root/.claude/**)", "Read(//root/.config/**)", "Read(//root/*.env*)", "Read(//proc/**)",
    "Edit(//etc/**)", "Write(//etc/**)",
]


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def now_tag() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


# ---------------------------------------------------------------- live API
def _env() -> dict:
    env = {}
    try:
        for line in open(ENV_FILE):
            line = line.strip().removeprefix("export ")
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return env


class Api:
    def __init__(self):
        env = _env()
        self.token = self._call("/api/auth/login", body={"employee_code": env.get("JADE_HR_USER", ""), "password": env.get("JADE_HR_PASS", "")})["access_token"]

    def _call(self, path, body=None, token=None, timeout=120):
        h = {"Content-Type": "application/json", "User-Agent": "jade-hr-problem-agent/1"}
        if token:
            h["Authorization"] = "Bearer " + token
        req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, h,
                                     method="POST" if body is not None else "GET")
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())

    def get(self, path):
        return self._call(path, token=self.token)

    def post(self, path, body):
        return self._call(path, body=body, token=self.token)


def health_commit() -> str:
    try:
        return json.loads(urllib.request.urlopen(URL + "/api/health", timeout=30).read()).get("commit") or ""
    except Exception:
        return ""


def ctc_snapshot(api: Api) -> dict:
    rows = api.get("/api/reports/ctc-as-per-salary")
    return {r["employee_id"]: {"name": r.get("name"), "code": r.get("employee_code"), "ctc": float(r.get("ctc_monthly") or 0)} for r in rows}


def salary_drops(before: dict, after: dict) -> list[str]:
    """Employees whose monthly CTC went down or vanished between two snapshots (pure, unit-tested)."""
    out = []
    for eid, b in before.items():
        a = after.get(eid)
        if b["ctc"] <= 0 or b.get("code") in ("99001", "99002"):  # dummy accounts are not in the report
            continue
        if a is None:
            out.append(f"{b['name']} ({b['code']}): {b['ctc']:.0f} -> missing from report")
        elif a["ctc"] < b["ctc"] - 0.5:
            out.append(f"{b['name']} ({b['code']}): {b['ctc']:.0f} -> {a['ctc']:.0f}")
    return out


# ---------------------------------------------------------------- git / verification
def sh(cmd, cwd, env=None, timeout=900, check=False):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})})
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:4])} failed: {(p.stderr or p.stdout)[-800:]}")
    return p


def changed_files(wt: str) -> list[str]:
    out = sh(["git", "status", "--porcelain", "--untracked-files=all"], wt, check=True).stdout
    files = []
    for line in out.splitlines():
        path = line[3:]
        if " -> " in path:
            files += path.split(" -> ")
        else:
            files.append(path)
    return [f.strip('"') for f in files if f]


def blocked_files(files: list[str]) -> list[str]:
    return [f for f in files if any(p.search(f) for p in BLOCKED)]


def diff_lines(wt: str) -> int:
    sh(["git", "add", "-A", "-N"], wt)  # count new files too
    total = 0
    for line in sh(["git", "diff", "--numstat"], wt, check=True).stdout.splitlines():
        a, d, _ = line.split("\t", 2)
        total += (int(a) if a.isdigit() else 0) + (int(d) if d.isdigit() else 0)
    return total


def verify(wt: str, files: list[str]) -> tuple[bool, str]:
    """Same checks Vercel's build runs: backend tests always, frontend lint + build when frontend changed."""
    p = sh([sys.executable, "-m", "pytest", "backend/tests", "-q", "-x"], wt, env=TEST_ENV, timeout=900)
    report = "pytest: " + (p.stdout.strip().splitlines() or ["(no output)"])[-1]
    if p.returncode != 0:
        return False, report + "\n" + p.stdout[-3000:]
    if any(f.startswith("frontend/") for f in files):
        fe = os.path.join(wt, "frontend")
        for cmd in (["npm", "run", "lint"], ["npm", "run", "build"]):
            q = sh(cmd, fe, timeout=900)
            report += f"\n{' '.join(cmd)}: exit {q.returncode}"
            if q.returncode != 0:
                return False, report + "\n" + (q.stdout + q.stderr)[-3000:]
    return True, report


def make_worktree(tag: str) -> str:
    sh(["git", "fetch", "origin", "main", "-q"], REPO, check=True)
    wt = os.path.join(STATE, "worktrees", tag)
    sh(["git", "worktree", "add", "--detach", wt, "origin/main"], REPO, check=True)
    nm = os.path.join(REPO, "frontend", "node_modules")
    # the symlink below must never count as a change (.gitignore's "node_modules/" does not match a symlink)
    exclude = os.path.join(sh(["git", "rev-parse", "--git-common-dir"], REPO, check=True).stdout.strip(), "info", "exclude")
    exclude = exclude if os.path.isabs(exclude) else os.path.join(REPO, exclude)
    os.makedirs(os.path.dirname(exclude), exist_ok=True)
    if "/frontend/node_modules" not in (open(exclude).read() if os.path.exists(exclude) else ""):
        with open(exclude, "a") as f:
            f.write("\n/frontend/node_modules\n")
    if os.path.isdir(nm):
        os.symlink(nm, os.path.join(wt, "frontend", "node_modules"))
    return wt


def drop_worktree(wt: str) -> None:
    sh(["git", "worktree", "remove", "--force", wt], REPO)
    shutil.rmtree(wt, ignore_errors=True)
    sh(["git", "worktree", "prune"], REPO)


# ---------------------------------------------------------------- model
def parse_answer(text: str) -> dict:
    """Last JSON object in the model's final message that has an 'outcome' (pure, unit-tested)."""
    dec = json.JSONDecoder()
    found = None
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("outcome") in ("fixed", "answered", "needs_person"):
            found = obj
    if not found:
        raise RuntimeError("model gave no answer JSON")
    found.setdefault("reply", "")
    found.setdefault("detail", "")
    return found


def task_prompt(p: dict, work: str, shots: list[str]) -> str:
    lines = [
        f"Problem id: {p['id']}",
        f"Reported by: {p.get('reported_by') or 'unknown'} (employee code {p.get('reported_by_code') or '?'}) on {p.get('created_at')}",
        f"Page / screen: {p.get('where') or '(not given)'}",
        "", "What they wrote:", p.get("what_happened", ""),
    ]
    for f in p.get("follow_ups") or []:
        lines += ["", f"Follow-up from {f.get('by')} at {f.get('at')} (the earlier answer did not solve it):", f.get("note", "")]
    if p.get("agent_detail"):
        lines += ["", "Your previous notes on this problem:", p["agent_detail"]]
    if p.get("resolution_note") and p.get("follow_ups"):
        lines += ["", "Previous answer they received:", p["resolution_note"]]
    lines += ["", f"Work folder: {work}", "Screenshots (read every one):" if shots else "No screenshots were attached."]
    lines += [f"  {s}" for s in shots]
    lines += ["", "Today's date (UTC): " + datetime.now(timezone.utc).strftime("%Y-%m-%d"),
              "Investigate and resolve it following your charter, then print the answer JSON."]
    return "\n".join(lines)


def run_model(wt: str, work: str, prompt: str) -> tuple[dict, dict]:
    charter = open(os.path.join(HERE, "AGENT.md")).read()
    env = {k: v for k, v in os.environ.items() if not k.startswith("JADE_HR_")}
    env.update(TEST_ENV)
    cmd = ["claude", "-p", "--model", MODEL, "--append-system-prompt", charter,
           "--permission-mode", "dontAsk", "--allowedTools", *ALLOWED_TOOLS,
           "--disallowedTools", *DENIED_TOOLS, "--strict-mcp-config", "--add-dir", work, "--output-format", "json",
           "--max-budget-usd", BUDGET_USD, "--no-session-persistence"]
    p = subprocess.run(cmd, input=prompt, cwd=wt, capture_output=True, text=True, timeout=MODEL_TIMEOUT_S, env=env)
    try:
        meta = json.loads(p.stdout)
    except ValueError:
        raise RuntimeError(f"model run failed (exit {p.returncode}): {(p.stderr or p.stdout)[-600:]}")
    if meta.get("is_error"):
        raise RuntimeError(f"model run error: {str(meta.get('result'))[-600:]}")
    return parse_answer(meta.get("result") or ""), meta


def download_shots(p: dict, work: str) -> list[str]:
    out = []
    for i, s in enumerate(p.get("screenshots") or []):
        if not s.get("url"):
            continue
        ext = os.path.splitext(s.get("filename") or "")[1].lower() or ".png"
        path = os.path.join(work, f"screenshot_{i + 1}{ext if ext in ('.png', '.jpg', '.jpeg', '.webp', '.gif') else '.png'}")
        with urllib.request.urlopen(s["url"], timeout=60) as r, open(path, "wb") as f:
            f.write(r.read())
        out.append(path)
    return out


# ---------------------------------------------------------------- caps / alerts
def take_budget() -> bool:
    path = os.path.join(STATE, "daily_runs.json")
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        d = json.load(open(path))
    except Exception:
        d = {}
    if d.get(day, 0) >= DAILY_CAP:
        return False
    json.dump({day: d.get(day, 0) + 1}, open(path, "w"))
    return True


def alert(subject: str, text: str) -> None:
    try:
        sys.path.insert(0, os.path.join(REPO, "pipeline"))
        from hrpipe import alerts  # noqa: PLC0415
        alerts.send("[jade-hr Problems Agent] " + subject, text)
    except Exception as e:  # alerting must never break the run
        log(f"alert not sent ({e}): {subject}")


# ---------------------------------------------------------------- one problem
def ship(api: Api, wt: str, p: dict, ans: dict, files: list[str], run_dir: str) -> tuple[str, str, str]:
    """Commit, verify, push, wait for the deploy, check salaries. Returns (state, reply, commit)."""
    headline = (ans.get("summary") or p.get("what_happened", "")).strip().splitlines()[0][:72]
    msg = (f"Problems Agent: {headline}\n\nProblem {p['id']} reported by {p.get('reported_by')} ({p.get('where') or 'no page given'}).\n\n"
           f"{ans.get('detail', '')[:3000]}\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n")
    sh(["git", "add", "-A"], wt, check=True)
    subprocess.run(["git", "commit", "-q", "-F", "-"], cwd=wt, input=msg, text=True, check=True, capture_output=True)
    sh(["git", "fetch", "origin", "main", "-q"], wt, check=True)
    if sh(["git", "rebase", "origin/main"], wt).returncode != 0:
        sh(["git", "rebase", "--abort"], wt)
        ans["detail"] += "\n\nNot shipped: the change conflicts with newer commits on main."
        return "needs_person", "", ""
    ok, report = verify(wt, files)
    open(os.path.join(run_dir, "verify.txt"), "w").write(report)
    if not ok:
        ans["detail"] += "\n\nRunner verification failed:\n" + report[-2000:]
        return "needs_person", "", ""
    sha = sh(["git", "rev-parse", "HEAD"], wt, check=True).stdout.strip()

    os.makedirs(SNAP_DIR, exist_ok=True)
    before = ctc_snapshot(api)
    json.dump(before, open(os.path.join(SNAP_DIR, f"{now_tag()}_{p['id'][:8]}_pre.json"), "w"))
    push = sh(["git", "push", "origin", "HEAD:main"], wt, timeout=180)
    if push.returncode != 0:
        ans["detail"] += "\n\nPush refused: " + push.stderr[-500:]
        return "needs_person", "", ""
    log(f"pushed {sha[:12]} for problem {p['id']}; waiting for the deploy")

    deadline = time.time() + DEPLOY_TIMEOUT_S
    while time.time() < deadline and not sha.startswith(health_commit() or "~"):
        time.sleep(20)
    live = health_commit()
    if not live:  # health has no commit on this deploy: give Vercel a fixed window instead
        time.sleep(120)
    elif not sha.startswith(live):
        alert("deploy did not go live", f"Commit {sha[:12]} for problem {p['id']} was pushed but is not live after "
              f"{DEPLOY_TIMEOUT_S // 60} min (live: {live}). The Vercel build probably failed. Nothing was reverted.")
        ans["detail"] += f"\n\nPushed {sha[:12]} but it never went live (Vercel build?)."
        return "needs_person", "", sha[:12]

    after = ctc_snapshot(api)
    json.dump(after, open(os.path.join(SNAP_DIR, f"{now_tag()}_{p['id'][:8]}_post.json"), "w"))
    drops = salary_drops(before, after)
    if drops:
        sh(["git", "fetch", "origin", "main", "-q"], wt)
        sh(["git", "checkout", "-q", "--detach", "origin/main"], wt)
        sh(["git", "revert", "--no-edit", sha], wt)
        rv = sh(["git", "push", "origin", "HEAD:main"], wt, timeout=180)
        alert("salary drop: fix reverted", f"After deploying {sha[:12]} (problem {p['id']}) these salaries dropped:\n" + "\n".join(drops)
              + f"\n\nRevert pushed: {'yes' if rv.returncode == 0 else 'NO, revert by hand: ' + rv.stderr[-300:]}.\n"
              "If the values are still wrong after the revert deploys, restore them from the _pre snapshot in " + SNAP_DIR)
        ans["detail"] += "\n\nReverted automatically: salaries dropped after deploy:\n" + "\n".join(drops)
        return "needs_person", "", sha[:12]
    return "fixed", ans["reply"], sha[:12]


def pending_dir(pid: str) -> str:
    return os.path.join(STATE, "pending", pid)


def hold_for_approval(wt: str, p: dict, ans: dict, files: list[str], run_dir: str) -> tuple[str, str]:
    """The fix passed every automatic check: save it and wait for a person. Nothing is pushed."""
    ok, report = verify(wt, files)
    open(os.path.join(run_dir, "verify.txt"), "w").write(report)
    if not ok:
        ans["detail"] += "\n\nRunner verification failed:\n" + report[-2000:]
        return "needs_person", ""
    sh(["git", "add", "-A"], wt, check=True)
    patch = sh(["git", "diff", "--cached", "--binary"], wt, check=True).stdout
    d = pending_dir(p["id"])
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "change.patch"), "w").write(patch)
    json.dump({"answer": ans, "files": files}, open(os.path.join(d, "meta.json"), "w"), indent=1)
    ans["detail"] += f"\n\nFix ready, waiting for approval. Files: {', '.join(files)}. Tests, lint and build passed on the runner."
    alert("fix waiting for your approval", f"Problem {p['id']} from {p.get('reported_by')} ({p.get('where')}):\n{p.get('what_happened', '')[:400]}\n\n"
          f"Prepared fix touches: {', '.join(files)}. Tests, lint and build passed. Approve or decline on the Problems page; nothing goes live until you do.")
    return "awaiting_approval", "A fix is ready and waiting for approval before it goes live. " + (ans.get("reply") or "")


def handle_approved(api: Api, p: dict, dry: bool) -> None:
    """A person approved the saved fix: re-apply it to the newest main, re-check it, deploy it, compare salaries."""
    pid = p["id"]
    d = pending_dir(pid)
    patch_file, meta_file = os.path.join(d, "change.patch"), os.path.join(d, "meta.json")
    if dry:
        log(f"dry run: would deploy the approved fix for {pid}")
        return
    if not (os.path.exists(patch_file) and os.path.exists(meta_file)):
        api.post(f"/api/problems/{pid}/agent", {"state": "needs_person", "reply": "The approved fix could not be found on the runner, so the developer will redo it."})
        return
    meta = json.load(open(meta_file))
    ans = meta["answer"]
    wt = None
    try:
        wt = make_worktree(f"{pid[:8]}-appr-{now_tag()}")
        if sh(["git", "apply", "--index", "--3way", patch_file], wt).returncode != 0:
            api.post(f"/api/problems/{pid}/agent", {"state": "needs_person", "reply": "The approved fix no longer applies to the newest code (something changed since). The developer will redo it."})
            return
        files = changed_files(wt)
        bad, size = blocked_files(files), diff_lines(wt)
        if bad or size > MAX_DIFF_LINES or suspicious_added_lines(wt):
            api.post(f"/api/problems/{pid}/agent", {"state": "needs_person", "reply": "The approved fix failed the safety checks when re-applied. The developer will look at it."})
            return
        state, reply, commit = ship(api, wt, p, ans, files, os.path.dirname(patch_file))
        api.post(f"/api/problems/{pid}/agent", {"state": state, "reply": reply or ans.get("reply", ""), "detail": ans["detail"][-7900:], "commit": commit})
        if state in ("fixed", "answered"):
            shutil.rmtree(d, ignore_errors=True)
        log(f"problem {pid}: approved fix -> {state} {commit}")
    except Exception as e:
        log(f"problem {pid}: approved deploy failed: {e}")
        api.post(f"/api/problems/{pid}/agent", {"state": "needs_person", "reply": "Deploying the approved fix failed, so nothing went live.", "detail": str(e)[:1500]})
    finally:
        if wt:
            drop_worktree(wt)


def handle(api: Api, p: dict, dry: bool) -> None:
    pid = p["id"]
    attempts = (p.get("agent") or {}).get("attempts", 0)
    if attempts >= MAX_ATTEMPTS and (p.get("agent") or {}).get("state") in ("working", "failed"):
        if not dry:
            api.post(f"/api/problems/{pid}/agent", {"state": "needs_person", "reply": "The agent could not finish this one. The developer has been asked to look at it.",
                                                    "detail": (p.get("agent_detail") or "") + f"\nGave up after {attempts} attempts."})
        alert("gave up on a problem", f"Problem {pid} ({p.get('where')}): {p.get('what_happened', '')[:400]}\nGave up after {attempts} attempts.")
        return
    if not take_budget():
        log("daily model cap reached; leaving the rest for tomorrow")
        raise SystemExit(0)

    tag = f"{pid[:8]}-{now_tag()}"
    run_dir = os.path.join(STATE, "runs", tag)
    work = os.path.join(run_dir, "work")
    os.makedirs(work, exist_ok=True)
    if not dry:
        api.post(f"/api/problems/{pid}/agent", {"state": "working"})
    wt = None
    try:
        shots = download_shots(p, work)
        json.dump(p, open(os.path.join(work, "problem.json"), "w"), indent=1, default=str)
        wt = make_worktree(tag)
        prompt = task_prompt(p, work, shots)
        open(os.path.join(run_dir, "prompt.txt"), "w").write(prompt)
        log(f"problem {pid}: model run started ({MODEL})")
        ans, meta = run_model(wt, work, prompt)
        json.dump({"answer": ans, "cost_usd": meta.get("total_cost_usd"), "turns": meta.get("num_turns")}, open(os.path.join(run_dir, "answer.json"), "w"), indent=1)
        files = changed_files(wt)
        if files:
            open(os.path.join(run_dir, "change.patch"), "w").write(sh(["git", "diff"], wt).stdout + sh(["git", "diff", "--cached"], wt).stdout)
        state, reply, commit = ans["outcome"], ans["reply"], ""
        if state == "fixed" and not files:
            state = "answered"   # nothing to ship: it was resolved by explanation / verified in live data
        elif files and state != "fixed":
            ans["detail"] += f"\n\nProposed change kept as a patch (not shipped): {run_dir}/change.patch"
        elif files:
            bad, size = blocked_files(files), diff_lines(wt)
            sus = [] if bad else suspicious_added_lines(wt)
            if bad or sus or size > MAX_DIFF_LINES:
                why = (f"touches blocked files {bad}" if bad else
                       f"adds code that runs commands, uses the network or reads secrets: {sus[:5]}" if sus else
                       f"is {size} lines (limit {MAX_DIFF_LINES})")
                ans["detail"] += f"\n\nNot shipped: the change {why}. Patch: {run_dir}/change.patch"
                state = "needs_person"
            elif dry:
                ok, report = verify(wt, files)
                log(f"dry run: would ship {files}; verify ok={ok}\n{report}")
            elif APPROVAL_REQUIRED:
                state, reply = hold_for_approval(wt, p, ans, files, run_dir)
            else:
                state, shipped_reply, commit = ship(api, wt, p, ans, files, run_dir)
                reply = shipped_reply or reply
        if state == "needs_person" and ans["outcome"] == "fixed":
            reply = ("The agent found the cause and prepared a fix, but it could not be released automatically, "
                     "so the developer will review it. " + (ans["reply"] or ""))
        log(f"problem {pid}: {state} {commit}  cost=${meta.get('total_cost_usd')}")
        if dry:
            print(json.dumps({"state": state, "reply": reply, "detail": ans["detail"]}, indent=1))
        else:
            api.post(f"/api/problems/{pid}/agent", {"state": state, "reply": reply, "detail": ans["detail"][-7900:], "commit": commit})
            if state == "needs_person":
                alert("problem needs a person", f"Problem {pid} from {p.get('reported_by')} ({p.get('where')}):\n{p.get('what_happened', '')[:600]}\n\n"
                      f"Agent reply: {reply}\n\nNotes: {ans['detail'][-1500:]}\n\nRun folder: {run_dir}")
    except Exception as e:
        log(f"problem {pid}: run failed: {e}")
        if not dry:
            try:
                api.post(f"/api/problems/{pid}/agent", {"state": "failed", "detail": f"Run failed: {str(e)[:1500]}"})
            except Exception:
                pass
    finally:
        if wt:
            drop_worktree(wt)


def main() -> None:
    dry = "--dry-run" in sys.argv
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    os.makedirs(STATE, exist_ok=True)
    lock = open(os.path.join(STATE, "run.lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("another run is in progress")
        return
    api = Api()
    queue = api.get("/api/problems/agent-queue")["problems"]
    if only:
        queue = [p for p in queue if p["id"] == only]
    log(f"problem-agent: {len(queue)} waiting")
    queue.sort(key=lambda x: (x.get("agent") or {}).get("state") != "approved")   # approved fixes go out first
    for p in queue[:MAX_PER_RUN]:
        if (p.get("agent") or {}).get("state") == "approved":
            handle_approved(api, p, dry)
        else:
            handle(api, p, dry)
    log("problem-agent run finished")


if __name__ == "__main__":
    main()
