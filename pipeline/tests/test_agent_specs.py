"""Every pipeline job must be wired completely: a spec file, a script that exists, valid slots and regexes, known gates and hand-off topics.
Catches the quiet failures (a job added to the config but never able to run) before they reach the VPS."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from hrpipe import config  # noqa: E402

AGENTS = os.path.join(os.path.dirname(__file__), "..", "agents")
JOBS = config.JOBS
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _script(job):
    for part in job["cmd"]:
        if str(part).endswith((".py", ".sh")):
            return str(part)
    return None


@pytest.mark.parametrize("name", sorted(JOBS))
def test_job_is_wired_completely(name):
    j = JOBS[name]
    assert os.path.exists(os.path.join(AGENTS, f"{name}.md")), f"{name}: no spec file pipeline/agents/{name}.md"
    script = _script(j)
    assert script, f"{name}: cmd has no script"
    local = script.replace(config.ROOT, os.path.join(os.path.dirname(__file__), "..", ".."))
    assert os.path.exists(local), f"{name}: script {script} does not exist in the repo"
    assert j["slots"] and all(TIME.match(s) for s in j["slots"]), f"{name}: bad slots {j['slots']}"
    assert j["max_attempts"] >= 1 and j["timeout_s"] > 0 and j["window_min"] > 0
    for rx in ([j["success_re"]] if j.get("success_re") else []) + list(j.get("parse") or []):
        re.compile(rx)
    spec = open(os.path.join(AGENTS, f"{name}.md")).read()
    assert spec.lstrip().startswith(f"# {name}"), f"{name}: spec must start with '# {name}'"
    assert len(spec.strip().splitlines()) >= 3, f"{name}: spec is empty"


def test_no_spec_without_a_job():
    specs = {f[:-3] for f in os.listdir(AGENTS) if f.endswith(".md") and f not in ("README.md",)}
    extra = specs - set(JOBS)
    assert not extra, f"spec files with no job in config: {sorted(extra)}"


def test_after_topics_are_produced_by_some_job():
    produced = {j["emits"] for j in JOBS.values() if j.get("emits")}
    for name, j in JOBS.items():
        topic = (j.get("after") or {}).get("topic")
        if topic:
            assert topic in produced, f"{name}: waits for '{topic}' which no job emits"
