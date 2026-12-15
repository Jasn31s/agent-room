"""Run from the M1 root with uv run --locked python -m tests.audit_mutations.

Each subprocess changes one source expression in memory for its lifetime.
It runs the original suite, then checks P1-P3 against independent controls.
No module or Git file is rewritten.
"""
import importlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

# name, module, original fragment, replacement. The last three are coverage probes.
CASES = [
    ("M1", "hub", 'if reported != expected:', 'if True:'),
    ("M2", "hub", 'rule["decision"] == "allow"', 'False'),
    ("M3", "hub", 'sender = row["sender_name"] or row["sender_kind"]', 'sender = row["sender_kind"]'),
    ("M4", "hub", 'auto_turns_left-1', 'auto_turns_left-2'),
    ("M5", "hub", "status='expired', decided_by", "status='denied', decided_by"),
    ("M6", "sanitize", 'drop.add("content")', 'drop.update(("content", "summary"))'),
    ("M7", "hub", 'if running:', 'if running or self._locked_profile_id(provider):'),
    ("P1", "server", '"status": 401', '"status": 403'),
    ("P2", "hub", 'PEER_REASONING = 5', 'PEER_REASONING = 1'),
    ("P3", "hub", 'ORDER BY m.id"', 'ORDER BY m.id DESC"'),
]


def run_one(case):
    label, short, old, new = case
    module = importlib.import_module("agent_room." + short)
    path = Path(module.__file__)
    source = path.read_text()
    if source.count(old) != 1:
        raise ValueError(f"{label} no longer matches exactly once")
    line = source[:source.index(old)].count("\n") + 1
    exec(compile(source.replace(old, new), str(path), "exec"), module.__dict__)
    suite = unittest.defaultTestLoader.discover("tests", pattern="test_*.py", top_level_dir=".")
    result = unittest.TestResult()
    suite.run(result)
    failures = [(case.id(), trace.strip().splitlines()[-1]) for case, trace in result.failures + result.errors]
    if result.testsRun != 18 or result.skipped or any("FailedTest" in name for name, _ in failures):
        raise RuntimeError("expected the complete 18-test baseline")
    print(label, f"{short}.py:{line}", result.testsRun, "ran", len(failures), "failed")
    for name, message in failures:
        print(" ", name, message[:130])
    controls = {"P1": "http_identity", "P2": "reasoning_and_redaction", "P3": "reopen_real_http"}
    if label in controls:
        probe = "tests.audit_m1.Audit.test_control_" + controls[label]
        control = unittest.TestResult()
        unittest.defaultTestLoader.loadTestsFromName(probe).run(control)
        if control.errors or control.skipped or control.testsRun != 1:
            raise RuntimeError("control could not run", control.errors)
        print("control", label, controls[label], len(control.failures), "failed")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        run_one(CASES[int(sys.argv[1])])
    else:
        for index in range(len(CASES)):
            with tempfile.TemporaryDirectory() as home:
                subprocess.run([sys.executable, "-m", "tests.audit_mutations", str(index)],
                               check=True, timeout=90, env={**os.environ, "TMPDIR": home})
