"""Read-only access to the live jade-hr API for the Problems Agent.

    python3 /root/jade-hr/problem_agent/hr_read.py /api/employees?search=laki

Only GET. Logs in with the service account from /etc/jade-hr-sync.env (the model never sees the password).
Large responses are trimmed so they fit in the model's context.
"""

import json
import os
import sys
import urllib.error
import urllib.request

URL = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
ENV_FILE = "/etc/jade-hr-sync.env"
TOKEN_CACHE = "/var/lib/jade-hr-problem-agent/read_token"
MAX_CHARS = 60000


def _env() -> dict:
    env = {}
    try:
        for line in open(ENV_FILE):
            line = line.strip()
            if line.startswith("export "):
                line = line[7:]
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return env


def _login() -> str:
    env = _env()
    body = json.dumps({"employee_code": env.get("JADE_HR_USER", ""), "password": env.get("JADE_HR_PASS", "")}).encode()
    req = urllib.request.Request(URL + "/api/auth/login", body, {"Content-Type": "application/json"})
    token = json.loads(urllib.request.urlopen(req, timeout=60).read())["access_token"]
    try:
        os.makedirs(os.path.dirname(TOKEN_CACHE), exist_ok=True)
        with open(os.open(TOKEN_CACHE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(token)
    except OSError:
        pass
    return token


def get(path: str):
    if not path.startswith("/api/"):
        raise SystemExit("path must start with /api/")
    token = None
    try:
        token = open(TOKEN_CACHE).read().strip()
    except OSError:
        pass
    for attempt in range(2):
        token = token or _login()
        req = urllib.request.Request(URL + path, headers={"Authorization": "Bearer " + token}, method="GET")
        try:
            return json.loads(urllib.request.urlopen(req, timeout=120).read())
        except urllib.error.HTTPError as e:
            if e.code == 401 and attempt == 0:
                token = None
                continue
            raise SystemExit(f"HTTP {e.code}: {e.read()[:500].decode(errors='replace')}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    out = json.dumps(get(sys.argv[1]), indent=1, ensure_ascii=False, default=str)
    if len(out) > MAX_CHARS:
        out = out[:MAX_CHARS] + f"\n... trimmed ({len(out)} chars). Narrow the query (search=, limit=, a date range)."
    print(out)
