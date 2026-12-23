"""Undo one of M3's access, interrupt and rule checks at a time and show that a suite notices (M3_PLAN.md, AC-15).

    uv run --locked --group ui python -m tests.m3_mutations
    MUTATION_JOBS=4 uv run --locked --group ui python -m tests.m3_mutations   # several suites at a time

The method, the catalogue and the thirteen suites are those of tests/remediation_mutations.py. M3's own cases run
against tests.m3_ui, and the catalogue's three cases in what M3 changed in server.py against the thirteen suites.
W9 and W10 came with M3_REMEDIATION.md; the plan's AC-15 names the other 14.
Unlike there, a suite that hangs has not noticed anything, and the tests that noticed are named.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from pathlib import Path

from . import audit_mutations, remediation_mutations as catalogue

SUITE_TIMEOUT = 1800  # seconds; unmutated, m3_ui takes about 500 alone
CASES = [
    # --- who may ask (web.py)
    ("W1", "web", "if not self._signed_in(request):", "if False:"),
    ("W2", "web", 'if request.headers.getlist("host") != [self.hub.base_url.removeprefix("http://")]:', "if False:"),
    ("W3", "web", 'if request.headers.getlist("origin") != [self.hub.base_url]:', 'if not request.headers.getlist("origin"):'),
    ("W4", "web", 'if request.headers.getlist("origin") != [self.hub.base_url]:',
     'if request.headers.getlist("origin") not in ([], [self.hub.base_url]):'),
    ("W5", "web", "self.login = None  # used up before the cookie exists", "pass"),
    ("W6", "web", "path=self.path, httponly=True", 'path="/", httponly=True'),
    ("W7", "web", "frame-ancestors 'none'; ", ""),
    ("W8", "web", "if args.keys() - ACTIONS[action]:", "if False:"),
    # M3_REMEDIATION.md: the tab's secret
    ("W9", "web", "return any(secret in self.sessions.get(_hash(cookie), ()) for cookie in self._cookies(request))",
     "return any(_hash(cookie) in self.sessions for cookie in self._cookies(request))"),  # the cookie is enough
    ("W10", "web", "secret in self.sessions.get(_hash(cookie), ())",
     "_hash(cookie) in self.sessions and any(secret in known for known in self.sessions.values())"),  # any session's secret will do
    # --- what an interrupt does to approvals and launches (hub.py)
    ("I1", "hub", 'self._deny(rid, INTERRUPTED, "expired")', "pass"),
    ("I2", "hub", """if exits and agent_id in self._relaunch and launch.ending and await asyncio.shield(launch.ending) \\
                    and agent_id in self._relaunch:""", "if exits and launch.ending and await asyncio.shield(launch.ending):"),
    # --- a revoked rule stays in force, and nothing says so (hub.py)
    ("V1", "hub", """self._write("UPDATE permission_rules SET scope='agent', scope_id=NULL WHERE id=?", (rule_id,))
        if not self._holds("permission_rules", rule_id, scope="agent", scope_id=None):""", "if False:"),
]
EXISTING = ("H03e", "M01b", "M01c")
THIRTEEN = list(catalogue.SUITES)
CONTROL = catalogue.UNMUTATED[0]


def unmatched():
    """The fragments, of every catalogue, that do not match their source exactly once."""
    root = Path(__file__).parent.parent / "agent_room"
    return [label for label, module, old, _ in [*CASES, *catalogue.CASES, *audit_mutations.CASES]
            if (root / module if module.endswith(".sql") else Path(find_spec("agent_room." + module).origin)).read_text().count(old) != 1]


def in_this_process(label, suite):
    """catalogue.run_suite(), which prints how many tests failed, and then which."""
    kept = []

    class Kept(unittest.TestResult):
        def __init__(self):
            super().__init__()
            kept.append(self)

    unittest.TestResult = Kept
    catalogue.CASES += CASES
    catalogue.SUITES["m3_ui"] = "tests.m3_ui"
    catalogue.run_suite(label, suite)
    names = {getattr(case, "test_case", case).id().rsplit(".", 1)[1] for case, _ in kept[0].failures + kept[0].errors
             if case.id() not in catalogue.SUPERSEDED}
    print("NAMES " + " ".join(sorted(names)), flush=True)


def run(job):
    """Returns (label, suite, "failed/run" or why there is no result, the tests that failed)."""
    label, suite = job
    with tempfile.TemporaryDirectory() as home:
        try:
            done = subprocess.run([sys.executable, "-m", "tests.m3_mutations", label, suite], timeout=SUITE_TIMEOUT,
                                  env={**os.environ, "TMPDIR": home}, capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            return label, suite, "hung", ""
    out = {line.split()[0]: line.split(maxsplit=1)[1:] for line in done.stdout.splitlines() if line.startswith(("RESULT ", "NAMES "))}
    if done.returncode or "RESULT" not in out:
        return label, suite, "ERROR " + (done.stderr.strip().splitlines() or ["no output"])[-1][:120], ""
    return label, suite, out["RESULT"][0].split()[-1], "".join(out["NAMES"])


if __name__ == "__main__":
    if len(sys.argv) == 3:
        in_this_process(*sys.argv[1:])
        sys.exit(0)
    if wrong := unmatched():
        sys.exit(f"these fragments do not match exactly once: {wrong}")
    print(f"{len(CASES) + len(catalogue.CASES) + len(audit_mutations.CASES)} fragments match exactly once", flush=True)
    jobs = [(CONTROL, suite) for suite in ("m3_ui", *THIRTEEN)]
    cases = [(case[0], "m3_ui") for case in CASES] + [(label, suite) for label in EXISTING for suite in THIRTEEN]
    with ThreadPoolExecutor(int(os.environ.get("MUTATION_JOBS", "1"))) as pool:
        control = list(pool.map(run, jobs))  # first: a suite that fails by itself would "notice" every case
        for _, suite, outcome, names in control:
            print(f"unmutated {suite}: {outcome} {names}", flush=True)
        if not all(outcome.startswith("0/") for _, _, outcome, _ in control):
            sys.exit("the unmutated suites do not pass: no case can be judged")
        noticed, broken = set(), []
        for label, suite, outcome, names in pool.map(run, cases):
            if "/" not in outcome or outcome.startswith("ERROR"):
                broken.append((label, suite))
            elif not outcome.startswith("0/"):
                noticed.add(label)
            if not outcome.startswith("0/"):
                print(f"{label} {suite}: {outcome} {names}", flush=True)
    labels = {label for label, _ in cases}
    print(f"{len(labels)} cases in {len(cases)} suite runs: {len(noticed)} detected; survived: {sorted(labels - noticed)}; "
          f"without a result: {broken}")
    sys.exit(1 if broken or labels != noticed else 0)
