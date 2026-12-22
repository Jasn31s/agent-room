"""Undo one of M4's rules at a time and show that tests/m4_verify.py notices (M4_PLAN.md, AC-21).

    uv run --locked python -m tests.m4_mutations
    MUTATION_JOBS=4 uv run --locked python -m tests.m4_mutations        # several suites at a time
    uv run --locked python -m tests.m4_mutations A5c A8b                # some cases, without the rest

A case is named after its criterion. The method, the catalogue and the thirteen suites are those of
tests/remediation_mutations.py. The nine cases of the catalogue that decide an approval or a turn credit, in functions
that M4 changed, run against the thirteen suites. A suite that hangs has not noticed anything.
"""
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import m3_mutations, remediation_mutations as catalogue

SUITE_TIMEOUT = 400  # seconds; unmutated, m4_verify takes about 60 alone
CASES = [
    # AC-1 to AC-4: an agent's worktree
    ("A1a", "adapters", "cwd = hub._workdir(agent)", 'cwd = agent["worktree_path"] or hub._project(agent["room_id"])[0]'),
    ("A1b", "verify", "os.fchmod(folder, 0o700)", "os.fchmod(folder, 0o755)"),
    ("A2a", "verify", """/{home}-worktrees/{room}/{name}\"""", """/{home}/worktrees/{room}/{name}\""""),
    ("A2b", "hub", "and self._leads_to_protected(a, tool, tool_input):", "and False:"),
    ("A2c", "hub", "[os.path.normpath(path), os.path.realpath(path)]", "[os.path.normpath(path)]"),
    ("A2d", "hub", "[os.path.normpath(path), os.path.realpath(path)]", "[os.path.realpath(path)]"),
    ("A3a", "verify", """if f"{other}/".startswith(f"{branch}/") or f"{branch}/".startswith(f"{other}/"):""", "if False:"),
    ("A3b", "verify", "if os.path.lexists(there):", "if False:"),
    ("A3c", "hub", """if a["worktree_path"] and not (os.path.isdir(path) and os.path.realpath(path) == path):""", "if False:"),
    ("A3d", "hub", "if repository else (path, False)", 'if os.path.lexists(path + "/.git") else (path, False)'),
    ("A3e", "verify", """    for name in FOLDERS:
        _try_delete(Path(home) / name)""", """    for name in ("kept",):
        _try_delete(Path(home) / name)"""),
    ("A3f", "verify", "os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder", "os.O_RDONLY | os.O_DIRECTORY, dir_fd=folder"),
    ("A3g", "hub", "(os.path.isdir(path) and os.path.realpath(path) == path)", "os.path.isdir(path)"),
    ("A3h", "adapters.process", """[ "$(pwd -P)" = "$0" ] && """, ""),
    ("A3i", "adapters", "cwd = Exact(cwd)", "pass"),
    ("A3j", "hub", "if os.path.lexists(home / name) and not (home / DB_NAME).exists():", "if False:"),
    ("A4a", "verify", "for step in reversed(undo):", "for step in ():"),
    ("A4b", "verify", "undo.append(lambda: _drop_branch(shared, branch, base))", "pass"),
    ("A4c", "verify", "if _first_line(name, folder) == sha:", "if True:"),
    ("A4d", "verify", 'os.link(name + ".lock", name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)',
     'os.rename(name + ".lock", name, src_dir_fd=folder, dst_dir_fd=folder); _create(folder, name + ".lock", b"")'),
    ("A4e", "verify", "await _whole(asyncio.to_thread(_try_delete, new))", "pass"),
    ("A4f", "verify", "cwd, limit=LOOK, check=True", "cwd, limit=None, check=True"),
    ("A4g", "verify", "undo.append(lambda: _drop_entry(shared, entry))", "pass"),
    ("A4h", "verify", "undo.append(lambda: _move(home, path, tree, back=True))", "pass"),
    ("A4i", "verify", """    except BaseException:
        os.unlink(name, dir_fd=folder)
        raise""", """    except BaseException:
        raise"""),
    ("A4j", "verify", """        except BaseException:
            _drop_entry(shared, entry)
            raise""", """        except BaseException:
            raise"""),
    # AC-5: what the hub's git runs, and what a run can reach
    ("A5a", "verify", '"-c", "core.hooksPath=/dev/null", ', ""),
    ("A5b", "verify", "    return view\n", "    return shared\n"),
    ("A5c", "verify", '"--no-tags", str(_view(home, project)), sha', '"--no-tags", project, sha'),
    ("A5d", "hub", 'git.head(self.home, project, a["branch"])', 'git.commit(self.home, a["worktree_path"], "HEAD")'),
    ("A5e", "verify", 'env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.path.expanduser("~"), "LC_ALL"', 'env = {**os.environ, "LC_ALL"'),
    ("A5f", "verify", 'env = {"PATH": os.environ.get("PATH", os.defpath), "LANG"', 'env = {**os.environ, "LANG"'),
    ("A5g", "verify", """await _git("init", "--quiet", str(repo), cwd=where, limit=left())
            await _git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(_view(home, project)), sha, cwd=repo, limit=left())""",
     """await _git("clone", "--quiet", "--no-checkout", "--no-local", str(_view(home, project)), str(repo), cwd=where, limit=left())"""),
    ("A5h", "verify", """await _git("init", "--quiet", str(repo), cwd=where, limit=left())
            await _git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(_view(home, project)), sha, cwd=repo, limit=left())""",
     """await _git(f"--git-dir={_view(home, project)}", "worktree", "add", "--quiet", "--force", "--detach", str(repo), sha, cwd=where, limit=left())"""),
    ("A5i", "verify", '"HEAD": "ref: refs/heads/none\\n", "config.lock": "",', '"HEAD": "ref: refs/heads/none\\n",'),
    ("A5j", "verify", "if there != VIEW | {name: str(shared / name) for name in LINKS} or len(there) != len(os.listdir(folder)):", "if False:"),
    ("A5l", "verify", " or len(there) != len(os.listdir(folder)):", ":"),
    ("A5m", "verify", "_outside(home, shared, *(shared / name for name in LINKS))", "_outside(home, shared)"),
    ("A5k", "verify", 'if os.path.realpath(own) != str(shared / "worktrees" / own.name):', "if False:"),
    # AC-6 to AC-8: requests and approvals
    ("A6a", "hub", 'allowed, reason = await self.request_permission(a["id"], "verify", call, asking=run.launch, own=True)', "allowed, reason = True, None"),
    ("A6b", "hub", 'return {"run": run_id, "commit": sha}', 'return {"run": run_id}'),
    ("A7a", "hub", "if not tests.strip():", "if False:"),
    ("A7b", "hub", "if not repository:\n            raise", "if False:\n            raise"),
    ("A7c", "hub", 'if a and not own and ref.startswith(("HEAD", "@")):', "if False:"),
    ("A7d", "hub", "if not (ref is None and a) and not (isinstance(ref, str) and 0 < len(ref) <= 200):", 'ref = "HEAD" if ref is None and not a else ref\n        if False:'),
    ("A7e", "hub", """if a["kind"] != "spawned" or a["room_id"] != room_id:""", "if False:"),
    ("A7f", "hub", """if a and self.db.execute(f"SELECT 1 FROM test_runs WHERE requested_by_agent_id=? AND state IN {UNFINISHED}",
                                 (agent_id,)).fetchone():""", "if False:"),
    ("A7g", "schema.sql", "CREATE UNIQUE INDEX test_runs_unfinished", "CREATE INDEX test_runs_unfinished"),
    ("A7h", "hub", """self._permit(self.agent(agent_id), "request_verification", {"ref": ref})""", "self.agent(agent_id)"),
    ("A7i", "hub", "if a and (self._asker(agent_id, room_id, ref)[1] is not launch or launch.interrupts != turn):", "if a and launch.interrupts != turn:"),
    ("A7j", "hub", 'if tool == "verify" and not own:', "if False:"),
    ("A7k", "hub", "if not (_plain(test_command) and _plain(setup_command)):", "if not (isinstance(test_command, str) and isinstance(setup_command, str)):"),
    ("A7l", "hub", ' and (name, value) != ("ref", "HEAD"):', ":"),
    ("A7m", "verify", "\\tuseReplaceRefs = false\\n", ""),
    ("A7n", "verify", "if len(found) > 1 or len(begins) > 1:", "if False:"),
    ("A7o", "verify", 'return commit if commit == sha or name.startswith("refs/tags/") else None', "return commit"),
    ("A8a", "hub", 'for k, v in clean.items() if k != "commit"}', "for k, v in clean.items()}"),
    ("A8b", "hub", 'for k, v in clean.items() if k != "commit"}', 'for k, v in clean.items() if k == "setup_command"}'),
    ("A8c", "hub", 'if tool == "verify":  # else', "if False:  # else"),
    # AC-9 and AC-10: results
    ("A9a", "verify", "await _whole(asyncio.to_thread(_try_delete, where))", "pass"),
    ("A9b", "verify", """["rm", "-rf", "--", str(path)]""", """["rm", "-rf", "--", f"{path}/"]"""),
    ("A9c", "verify", """subprocess.run(["find", str(path), "-type", "d", "!", "-perm", "-700", "-exec", "chmod", "u+rwx", "{}", ";"], stderr=subprocess.DEVNULL)""", "pass"),
    ("A9d", "hub", "async with self._turn:", "async with asyncio.Lock():"),
    ("A9e", "hub", """*("| " + line for line in output.splitlines()),""", """*output.splitlines(),"""),
    ("A9f", "hub", """"End of what it printed.", verdict])""", """"End of what it printed."])"""),
    ("A9g", "verify", "    text = scrub(text)\n    return text[EDGE if cut else 0:][-OUTPUT:]", "    return scrub(text[EDGE if cut else 0:][-OUTPUT:])"),
    ("A9h", "verify", "text[EDGE if cut else 0:]", "text[0:]"),
    ("A9i", "verify", "(bytes(tail.kept), True) if tail.cut else (raw + bytes(tail.kept), cut)", "(raw + bytes(tail.kept), cut or not raw and tail.cut)"),
    ("A9j", "verify", "del self.kept[:-RAW]", "pass"),
    ("A9k", "verify", """text = text.replace(f"{here}/repo", ".").replace(here, "<run>")""", "pass"),
    ("A9l", "verify", "await _whole(asyncio.to_thread(_delete, where))", "pass"),
    ("A9m", "hub", """"End of what it printed.", verdict])""", "verdict])"),
    ("A9n", "verify", """await _git("init", "--quiet", str(repo), cwd=where, limit=left())
            await _git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(_view(home, project)), sha, cwd=repo, limit=left())""",
     """await _git("clone", "--quiet", "--shared", "--no-checkout", "--no-tags", "--origin", "x", str(_view(home, project)), str(repo), cwd=where, limit=left())
            await _git("remote", "remove", "x", cwd=repo, limit=left())"""),
    ("A9o", "verify", 'LINKS = ("objects", "refs", "packed-refs")', 'LINKS = ("objects", "refs", "packed-refs", "shallow")'),
    ("A9p", "verify", 'if (_git_dirs(project)[1] / "shallow").exists():', "if False:"),
    ("A9q", "verify", '"--no-auto-gc", "--no-tags",', '"--no-auto-gc", "--tags",'),
    ("A9r", "verify", '"-type", "d", "!",', '"!",'),
    ("A10", "hub", 'return r["sender_kind"] == "agent" or r["kind"] == "test"', 'return r["sender_kind"] == "agent"'),
    # AC-11 to AC-19: how a run ends
    ("A11a", "verify", "code = await process.wait()  #",  # it waits for the output to end; the hub lets go of its own end first
     "code = await process.wait(); os.dup2(stdin, stdout); await asyncio.wait([tail.closed], timeout=6)  #"),
    ("A11b", "verify", "( (exec >/dev/null 2>&1; cat <&3; kill -KILL 0) & ); exec", "(exec >/dev/null 2>&1; cat <&3; kill -KILL 0) & exec"),
    ("A12a", "verify", "                if code != 0:", '                if code != 0 and (code is None or step == "tests"):'),
    ("A12b", "verify", "return code if code is None or code >= 0 else 128 - code, tail", "return code, tail"),
    ("A13a", "verify", "async with asyncio.timeout(limit):", "async with asyncio.timeout(None):"),
    ("A13b", "verify", "return max(began + limit - loop.time(), 0)", "return limit"),
    ("A14", "hub", 'ending = "error", type(failure).__name__', 'ending = "failed", type(failure).__name__'),
    ("A15a", "hub", 'if not allowed:\n                return "denied", reason', "if False:\n                pass"),
    ("A15b", "hub", """self._withdraw(launch, f"agent {final}")""", "pass"),
    ("A15c", "hub", "self._withdraw(launch, INTERRUPTED)", "pass"),
    ("A15d", "hub", """run.stopped, run.told = ("denied", why), False""", """run.stopped = ("denied", why)"""),
    ("A15e", "hub", "stale = self._stale(run.launch, judged)", "stale = None"),
    ("A15f", "hub", "if not stale and ruled and not self._decide_by_rule(*judged):", "if False:"),
    ("A15g", "hub", "if run.launch is launch and not run.begun and run.stopped is None:", "if run.launch is launch and run.stopped is None:"),
    ("A15h", "hub", " or launch.interrupts != turn):", "):"),
    ("A16", "hub", "            run.stopped = CANCELLED\n            run.task.cancel()", "            run.stopped = CANCELLED"),
    ("A17", "hub", """result, ending, run.told = None, ("interrupted", "the hub was shut down"), False""", """result, ending = None, ("cancelled", None)"""),
    ("A18a", "verify", "( (exec >/dev/null 2>&1; cat <&3; kill -KILL 0) & ); ", ""),
    ("A18b", "hub", "            self._settle_runs()\n            git.tidy(self.home)", "            git.tidy(self.home)"),
    ("A18c", "hub", """if told:
                self._write("INSERT INTO deliveries""", """told = row["requested_by_agent_id"]
            if told:
                self._write("INSERT INTO deliveries"""),
    ("A19", "hub", "        self._open()\n        self._settle_runs()\n        run = self._runs.get", "        self._open()\n        run = self._runs.get"),
]
EXISTING = ("H01a", "H02a", "H02c", "H03a", "XCMD", "R08a", "R08b", "V01e", "W03")
THIRTEEN = list(catalogue.SUITES)
CONTROL = catalogue.UNMUTATED[0]


def apply(label):
    """Make one change in this process: for the hub that a test runs in a child process (tests/m4_child.py)."""
    _, short, old, new = next(case for case in [*CASES, catalogue.UNMUTATED] if case[0] == label)
    if not short.endswith(".sql"):  # that one is not about a hub that is killed
        module = importlib.import_module("agent_room." + short)
        exec(compile(Path(module.__file__).read_text().replace(old, new), module.__file__, "exec"), module.__dict__)


def unmatched():
    """The fragments, of every catalogue, that do not match their source exactly once."""
    root = Path(__file__).parent.parent / "agent_room"
    files = {"adapters": "adapters/__init__.py", "adapters.process": "adapters/process.py", "schema.sql": "schema.sql"}
    return m3_mutations.unmatched() + [label for label, short, old, _ in CASES
                                       if (root / files.get(short, f"{short}.py")).read_text().count(old) != 1]


def in_this_process(label, suite):
    """catalogue.run_suite(), which prints how many tests failed, and then which."""
    kept = []

    class Kept(unittest.TestResult):
        def __init__(self):
            super().__init__()
            kept.append(self)

    unittest.TestResult = Kept
    catalogue.CASES += CASES
    catalogue.SUITES["m4_verify"] = "tests.m4_verify"
    catalogue.run_suite(label, suite)
    names = {getattr(case, "test_case", case).id().rsplit(".", 1)[1] for case, _ in kept[0].failures + kept[0].errors
             if case.id() not in catalogue.SUPERSEDED}
    print("NAMES " + " ".join(sorted(names)), flush=True)


def run(job):
    """Returns (label, suite, "failed/run" or why there is no result, the tests that failed)."""
    label, suite = job
    with tempfile.TemporaryDirectory() as home:
        env = {**os.environ, "TMPDIR": home} | ({"M4_MUTATION": label} if suite == "m4_verify" else {})
        try:
            done = subprocess.run([sys.executable, "-m", "tests.m4_mutations", "--suite", label, suite], timeout=SUITE_TIMEOUT,
                                  env=env, capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            return label, suite, "hung", ""
    out = {line.split()[0]: line.split(maxsplit=1)[1:] for line in done.stdout.splitlines() if line.startswith(("RESULT ", "NAMES "))}
    if done.returncode or "RESULT" not in out:
        return label, suite, "ERROR " + (done.stderr.strip().splitlines() or ["no output"])[-1][:120], ""
    return label, suite, out["RESULT"][0].split()[-1], "".join(out["NAMES"])


def main(only):
    if wrong := unmatched():
        sys.exit(f"these fragments do not match exactly once: {wrong}")
    cases = [(case[0], "m4_verify") for case in CASES] + [(label, suite) for label in EXISTING for suite in THIRTEEN]
    cases = [case for case in cases if not only or case[0] in only]
    print(f"every fragment matches exactly once; {len({label for label, _ in cases})} cases, {len(cases)} suite runs", flush=True)
    with ThreadPoolExecutor(int(os.environ.get("MUTATION_JOBS", "1"))) as pool:
        control = list(pool.map(run, [(CONTROL, suite) for suite in dict.fromkeys(suite for _, suite in cases)]))
        for _, suite, outcome, names in control:  # first: a suite that fails by itself would "notice" every case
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
    survived = sorted({label for label, _ in cases} - noticed)
    print(f"{len(noticed)} detected; survived: {survived}; without a result: {broken}")
    sys.exit(1 if broken or survived else 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--suite"]:
        in_this_process(*sys.argv[2:])
    else:
        main(sys.argv[1:])
