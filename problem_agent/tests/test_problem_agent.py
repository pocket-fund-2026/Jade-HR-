import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import problem_agent as pa  # noqa: E402


def test_parse_answer_takes_last_outcome_object():
    text = 'I looked at {"x": 1}.\nDone.\n{"outcome": "fixed", "reply": "Saved now.", "detail": "payroll.py", "summary": "Fix x"}'
    a = pa.parse_answer(text)
    assert a["outcome"] == "fixed" and a["reply"] == "Saved now."


def test_parse_answer_requires_outcome():
    try:
        pa.parse_answer('{"reply": "hi"}')
    except RuntimeError:
        return
    raise AssertionError("should refuse")


def test_blocked_files():
    files = ["backend/payroll.py", "sql/031_x.sql", "frontend/package.json", "problem_agent/AGENT.md",
             "vercel.json", "backend/.env", "frontend/src/pages/admin/Problems.jsx", "pipeline/hrpipe/config.py"]
    assert pa.blocked_files(files) == ["sql/031_x.sql", "frontend/package.json", "problem_agent/AGENT.md",
                                       "vercel.json", "backend/.env", "pipeline/hrpipe/config.py"]


def test_salary_drops_flags_lower_and_missing_only():
    before = {"a": {"name": "A", "code": "1", "ctc": 50000}, "b": {"name": "B", "code": "2", "ctc": 30000},
              "c": {"name": "C", "code": "3", "ctc": 0}, "d": {"name": "D", "code": "4", "ctc": 20000}}
    after = {"a": {"ctc": 50000}, "b": {"ctc": 0}, "d": {"ctc": 25000}}
    drops = pa.salary_drops(before, after)
    assert len(drops) == 1 and drops[0].startswith("B (2): 30000 -> 0")
    assert pa.salary_drops(before, {"a": {"ctc": 50000}, "d": {"ctc": 20000}, "b": {"ctc": 30000}}) == []
    assert "missing" in pa.salary_drops({"x": {"name": "X", "code": "9", "ctc": 1}}, {})[0]


def test_task_prompt_includes_follow_ups_and_shots():
    p = {"id": "p1", "what_happened": "Out time wrong", "where": "Attendance", "follow_ups": [{"by": "Laki", "at": "t", "note": "still wrong"}],
         "agent_detail": "tried X", "resolution_note": "fixed X"}
    t = pa.task_prompt(p, "/w", ["/w/screenshot_1.png"])
    assert "still wrong" in t and "/w/screenshot_1.png" in t and "tried X" in t and "fixed X" in t


def test_blocked_files_security_and_executable_config():
    files = ["backend/auth.py", "backend/routers/auth.py", "backend/tests/conftest.py", "frontend/vite.config.js",
             "backend/config.py", "backend/payroll.py", "frontend/src/pages/Login.jsx", "backend/routers/leave.py"]
    assert pa.blocked_files(files) == ["backend/auth.py", "backend/routers/auth.py", "backend/tests/conftest.py",
                                       "frontend/vite.config.js", "backend/config.py"]


def test_suspicious_pattern():
    hit = ["import subprocess", "os.system('curl http://x')", "open('/etc/jade-hr-sync.env')", "x = eval(y)", "JADE_HR_PASS"]
    ok = ["fetch(url, { credentials: 'include' })", "const a = import.meta.env.VITE_API_URL", "total = sum(rows)", "# subprocess is not used"]
    assert all(pa.SUSPICIOUS_ADDED.search(l) for l in hit[:4] + hit[4:])
    assert not any(pa.SUSPICIOUS_ADDED.search(l) for l in ok[:3])
