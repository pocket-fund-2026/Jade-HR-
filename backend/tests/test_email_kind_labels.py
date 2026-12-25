"""Every email kind the backend writes has a name (and so a filter option) on the Email log page."""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _literal_kinds():
    found = set()
    files = [*ROOT.glob("*.py"), *(f for f in (ROOT / "backend").rglob("*.py") if "tests" not in f.parts and ".venv" not in f.parts)]
    for f in files:
        for node in ast.walk(ast.parse(f.read_text())):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name in ("send_email", "send_email_detailed", "send"):
                found |= {k.value.value for k in node.keywords if k.arg == "kind" and isinstance(k.value, ast.Constant)}
    return found


def test_every_email_kind_has_a_label():
    page = (ROOT / "frontend/src/pages/admin/EmailLog.jsx").read_text()
    block = page.split("const KIND_LABELS = {", 1)[1].split("};", 1)[0]
    labelled = set(re.findall(r"(\w+):\s*\"", block))
    built_at_runtime = {  # f-strings and helper arguments the scan above cannot read
        "offer_cancel", "offer_recall", "offer_people_changed", "access_revocation_notice", "access_revocation_left",
        "celebration_birthday", "celebration_anniversary",
    }
    assert not (_literal_kinds() | built_at_runtime) - labelled
