"""Send the Pedder Road Nov sheet to the live HR app's import endpoint as YOUR Accounts login.

  JADE_HR_USER=<your code> JADE_HR_PASS=<your password> python ops/post_pdr_register_nov.py           # dry run (default)
  JADE_HR_USER=... JADE_HR_PASS=... python ops/post_pdr_register_nov.py --apply                         # write
"""
import json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import load_pdr_register_nov as m

BASE = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")

def call(path, body, tok=None):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers={"content-type": "application/json", **({"authorization": "Bearer " + tok} if tok else {})})
    with urllib.request.urlopen(req, timeout=90) as r:
        return json.loads(r.read())

people, _ = m.parse()
rows = [dict(employee_code=p["code"], date=r["date"], shift_code=r["shift_code"], first_in=r["first_in"], last_out=r["last_out"],
             work_hours=r["work_hours"], ot_hours=r["ot_hours"], credit=r["credit"], remark=r["remark"])
        for p in people if p["code"] not in m.HOLD for r in p["rows"]]
tok = call("/api/auth/login", {"employee_code": os.environ["JADE_HR_USER"], "password": os.environ["JADE_HR_PASS"]})["access_token"]
res = call("/api/attendance-register/import", {"rows": rows, "dry_run": "--apply" not in sys.argv}, tok)
print(json.dumps(res, indent=1))
print("APPLIED" if "--apply" in sys.argv else "DRY RUN - nothing written; add --apply to load")
