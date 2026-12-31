"""Take one part of the wall or of Turbo's sandbox away at a time (ARCHITECTURE §10.3, §10.4) and see that tests/fence.py notices. Not a test suite:

    uv run --locked python -m tests.fence_mutations [LABEL ...]     MUTATION_JOBS=4 runs four at a time

What only macOS can notice, the rules themselves, is tried by the class Wall and by tests/attacks/ on a Mac.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent.parent
CASES = [
    # the wall around test runs
    ("wall", "verify", '_execute([*wall, "/bin/sh", "-c", line]', '_execute(["/bin/sh", "-c", line]'),
    ("knock", "verify", "if code:  # else its exit", "if False:  # else its exit"),
    ("holds", "hub", "if why := await asyncio.shield(self._wall):", "if False:"),
    ("once", "hub", "or self._wall.exception() or self._wall.result()", "or self._wall.exception()"),
    ("outside", "hub", "Run(launch, bool(outside and not a))", "Run(launch, bool(outside))"),
    ("setup", "verify", 'None if step == "setup" else closed', "closed"),
    ("online", "verify", 'None if step == "setup" else closed', "None"),
    ("link", "fence", "os.path.join(os.path.realpath(os.path.dirname(folder)), os.path.basename(folder))", "os.path.realpath(folder)"),
    ("sign", "fence", 'if re.search(r\'["\\\\\\x00-\\x1f]\', str(path)):', "if False:"),
    ("tools", "fence", "and not home.is_relative_to(p) and not private.is_relative_to(p)", ""),
    # the gate
    ("stores", "fence", "if name not in STORES:", "if not name:"),
    ("port", "fence", ":443 HTTP", r":\d+ HTTP"),
    ("told", "fence", "refused.add(", "str("),
    # an agent in the sandbox
    ("live", "hub", 'choice |= {"box": ""} if mode == TURBO and self.live else {}', ""),
    ("run", "hub", "if walled and not self._boxed(a):", "if False:"),
    ("others", "hub", 'if self._boxed(a) and tool not in ROOM and action != "verify":', "if False:"),
    ("deny", "hub", "        if rule and not allowed:", "        if rule and not allowed and not walled:"),
    ("denied", "hub", "if not allowed or launch.halted or launch.interrupting:", "if False:"),
    ("closed", "hub", "None if packages else await fence.listening(port)", "None if packages else [port]"),
    ("closed runs", "hub", "if closed and a and self._boxed(a):", "if False:"),
    ("packages", "hub", "None if packages else await fence.listening(port)", "None"),
    ("own folders", "hub", "            git.own_folders(*own)\n", ""),
    ("one at a time", "hub", "        async with launch.turn:\n", "        if True:\n"),
    ("ends", "hub", "launch.commands.add(task)", "pass"),
    ("back", "verify", "code, tail = await walled(PACK, env, copy, WRITE, (), (tmp,), new / \"rules\", home, (copy,), out)",
     'code, tail = await _execute(["/bin/sh", "-c", PACK], env, copy, WRITE, out=out)'),
    ("mode", "hub", 'if a["worktree_path"] and (self._boxed(a) or self.live and mode == TURBO):', "if False:"),
    ("lost", "hub", 'if a["worktree_path"] and not a["branch"] and not self._boxed(a):', "if False:"),
]


def run(case):
    label, short, old, new = case
    with tempfile.TemporaryDirectory() as there:
        shutil.copytree(ROOT / "agent_room", f"{there}/agent_room", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "tests", f"{there}/tests", ignore=shutil.ignore_patterns("__pycache__"))
        file, tmp = Path(there, "agent_room", f"{short}.py"), Path(there, "tmp")
        file.write_text(file.read_text().replace(old, new))
        tmp.mkdir()
        done = subprocess.run([sys.executable, "-m", "unittest", "tests.fence"], cwd=there, env={**os.environ, "TMPDIR": str(tmp)}, capture_output=True, text=True)
    failed = [line.split()[1] for line in done.stderr.splitlines() if line.startswith(("FAIL: ", "ERROR: "))]
    return label, failed if done.returncode and "Ran " in done.stderr else [done.stderr[-300:]] if done.returncode else []


def main(only):
    if wrong := [label for label, short, old, _ in CASES if (ROOT / "agent_room" / f"{short}.py").read_text().count(old) != 1]:
        sys.exit(f"these fragments do not match exactly once: {wrong}")
    cases = [("nothing changed", "fence", "", ""), *(case for case in CASES if not only or case[0] in only)]
    with ThreadPoolExecutor(int(os.environ.get("MUTATION_JOBS", "1"))) as pool:
        results = list(pool.map(run, cases))
    for label, failed in results:
        print(f"{label}: {', '.join(failed) or '-'}")
    survived = [label for label, failed in results[1:] if not failed]
    print(f"{len(results) - 1 - len(survived)} noticed; not noticed: {survived}")
    sys.exit(1 if survived or results[0][1] else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
