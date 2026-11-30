"""Record the comp-off the Nov 2026 Pedder Road sheet mentions, through POST /api/comp-off/settle (Accounts login).

  JADE_HR_USER=<code> JADE_HR_PASS=<pw> python ops/settle_comp_off_pdr_nov.py            # dry run
  JADE_HR_USER=<code> JADE_HR_PASS=<pw> python ops/settle_comp_off_pdr_nov.py --apply    # write

Reading of the notes (as in the sheet):
  * a note on an ABSENT day that the sheet pays ('Com Off Taken Of 25th Oct', 'Com Off Need To Use Of 31st') = that day
    was taken as comp-off against the day named in the note -> credit the named day, book the leave, mark used;
  * a note on any other day without the sheet's 'C' mark = comp-off earned and still to be used -> credit only.
A note without a month takes the day inside the 23 Oct - 22 Nov cycle (23-31 = Oct, 1-22 = Nov).
"""
import datetime as dt, json, os, re, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import load_pdr_register_nov as m

BASE = os.environ.get("JADE_HR_URL", "https://jade-hr.vercel.app")
MONTHS = {"oct": 10, "nov": 11}


def earned_date(note, taken):
    mm = re.search(r"(\d{1,2})\s*(?:st|nd|rd|th)?\s*(oct|nov)?", re.sub(r"(?i)com\s*off|comm\s*of|taken?e?|need|to|use|of|late|working|c\b", " ", note) if False else note, re.I)
    # find the day number that follows 'of' / 'off' / 'comm of'
    mm = re.search(r"(?:of|off)\s*(\d{1,2})\s*(?:st|nd|rd|th)?\s*(oct|nov)?", note, re.I) or re.search(r"(?:com\s*off|comm\s*of)\s*(\d{1,2})\s*(?:st|nd|rd|th)?\s*(oct|nov)?", note, re.I)
    if not mm:
        return None
    day = int(mm[1]); month = MONTHS.get((mm[2] or "").lower()) or (10 if day >= 23 else 11)
    return dt.date(2026, month, day)


def call(path, body=None, tok=None):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"content-type": "application/json", **({"authorization": "Bearer " + tok} if tok else {})})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


people, _ = m.parse()
items, skipped, seen = [], [], set()
for p in people:
    for r in p["rows"]:
        note = r["remark"]
        if not note or not re.search(r"com\s*off|comm\s*of", note, re.I):
            continue
        e = earned_date(note, r["date"])
        if e is None:
            skipped.append((p["code"], r["date"], note, "no date in note")); continue
        # taken = a paid absent day, or a day the sheet itself marks 'C' / 'C Off' in the first-punch cell
        taken = r["date"] if ((r["sheet_status"] == "A" and r["credit"] == 1.0) or re.search(r"\bC( Off)?$", note.strip())) else None
        key = (p["code"], e)
        if key in seen:
            skipped.append((p["code"], r["date"], note, f"credit of {e} already used by another day")); continue
        seen.add(key)
        items.append(dict(employee_code=p["code"], earned_date=e.isoformat(), taken_date=taken, note=note[:120]))
print(len(items), "items;", len(skipped), "skipped")
for s in skipped: print("  skipped:", s)
tok = call("/api/auth/login", {"employee_code": os.environ["JADE_HR_USER"], "password": os.environ["JADE_HR_PASS"]})["access_token"]
dry = "--apply" not in sys.argv
print("DRY RUN" if dry else "APPLYING (batches of 4; safe to re-run)")
for i in range(0, len(items), 4):  # each entry costs several round trips to the office database; keep a call under the 60 s limit
    res = call("/api/comp-off/settle", {"items": items[i:i + 4], "dry_run": dry}, tok)
    for x in res["results"]: print(" ", x["employee_code"], "earned", x["earned"], "taken", x.get("taken"), "->", x["result"])
