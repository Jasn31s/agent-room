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
    ("wall", "verify", '_execute([*wall, "/bin/sh", "-c", line], env, cwd, left(), out=out)\n        while', '_execute(["/bin/sh", "-c", line], env, cwd, left(), out=out)\n        while'),
    ("knock", "verify", "if code:  # else its exit", "if False:  # else its exit"),
    ("holds", "hub", "if why := await asyncio.shield(self._wall):", "if False:"),
    ("once", "hub", "or self._wall.exception() or self._wall.result()", "or self._wall.exception()"),
    ("outside", "hub", "Run(launch, bool(outside and not a))", "Run(launch, bool(outside))"),
    ("setup", "verify", 'None if step == "setup" else await', "await"),
    ("online", "verify", 'None if step == "setup" else await fence.listening(port) if alone else [port]', "None"),
    ("no time to knock", "verify", "if code is None:  # nobody", "if False:  # nobody"),
    ("watcher", "verify", '(cd /; trap "" HUP;', '(trap "" HUP;'),
    ("filter", "verify", "if port else {}", "if False else {}"),
    ("lfs", "verify", """,
       "-c", "filter.lfs.process=", "-c", "filter.lfs.smudge=", "-c", "filter.lfs.clean=", "-c", "filter.lfs.required=false")""", ")"),
    ("old tool", "verify", "if n in env and words in tail.kept), None)", "if False), None)"),
    ("piped", "verify", "    if refused:  # whatever", "    if code and refused:  # whatever"),
    ("said", "hub", '"outside the sandbox" if run.outside else ""', '"outside the sandbox" if run.outside and result.state == "passed" else ""'),
    ("uv", "verify", '(fence.OWN if closed is None else "")', '""'),
    ("homes", "fence", "for folder, name in MANAGERS.items() if name and (home / folder).is_dir()", "for folder, name in {}.items()"),
    ("links", "fence", "for link in sorted(links)),", "for link in ()),"),
    ("logins", "fence", '(regex #"/etc/npmrc$")', ""),
    ("link", "fence", "os.path.join(os.path.realpath(os.path.dirname(folder)), os.path.basename(folder))", "os.path.realpath(folder)"),
    ("sign", "fence", 'if re.search(r\'["\\\\\\x00-\\x1f]\', str(path)):', "if False:"),
    ("tools", "fence", "and not home.is_relative_to(p) and not private.is_relative_to(p)", ""),
    # the gate
    ("stores", "fence", "if name not in STORES:", "if not name:"),
    ("port", "fence", ":443 HTTP", r":\d+ HTTP"),
    ("told", "fence", "refused.add(name or", "str(name or"),
    ("name", "fence", "if (asked := _asks_for(hello)) != name:", "if (asked := _asks_for(hello)) is None:"),
    ("hidden", "fence", "elif kind == 0xFE0D:", "elif False:"),
    ("too late", "verify", "while code is not None and (name :=", "while (name :="),
    ("no commit there", "hub", "if box and not a and sha and", "if box and not a and"),
    ("two names", "fence", "or len(found) != 1 ", ""),
    ("first port", "fence", 'KNOCK = """for port; do', 'KNOCK = """for port in $1; do'),
    ("ages", "fence", '"npm_config_before": day, "PIP_UPLOADED_PRIOR_TO": day, ', ""),
    ("rules", "verify", 'where / "rules", home)', 'repo / "rules", home)'),
    ("environment", "verify", "env = {**env, **fence.who(", "env = {**os.environ, **env, **fence.who("),
    ("half a list", "fence", "if process.returncode or int(port) not in ports:", "if int(port) not in ports:"),
    ("no list", "fence", "if process.returncode or int(port) not in ports:", "if process.returncode:"),
    ("no port", "fence", "if 0 < (n := int(found)) < 1 << 16", "if (n := int(found))"),
    ("uv deeper", "fence", "*/pyproject.toml */*/pyproject.toml;", ";"),
    ("remembered", "verify", '_remembered(Path(env["TMPDIR"]))', "pass"),
    ("remembered through a link", "verify", "folder = _open(tmp.parent, tmp.name)", "folder = _open(tmp)"),
    # an agent in the sandbox
    ("live", "hub", 'choice |= {"box": ""} if mode == TURBO and self.live else {}', ""),
    ("run", "hub", "if walled and not self._boxed(a):", "if False:"),
    ("others", "hub", 'if self._boxed(a) and tool not in ROOM and action != "verify":', "if False:"),
    ("deny", "hub", "        if rule and not allowed:", "        if rule and not allowed and not walled:"),
    ("denied", "hub", "if not allowed or launch.halted or launch.interrupting:", "if False:"),
    ("closed", "hub", "None if packages else await fence.listening(port)", "None if packages else [port]"),
    ("closed runs", "hub", "alone = bool(a) and self._boxed(a)", "alone = False"),
    ("packages", "hub", "None if packages else await fence.listening(port)", "None"),
    ("own folders", "hub", "            git.own_folders(*own)\n", ""),
    ("a file there", "verify", " or folder.exists() and not folder.is_dir()", ""),
    ("its rules", "hub", 'box / "rules", self.home', 'box / "tmp" / "rules", self.home'),
    ("other rooms", "hub", '[Path(a["worktree_path"]).parent])', '[Path(a["worktree_path"]).parent.parent])'),
    ("in its copy", "adapters/__init__", "if boxed := hub._boxed(agent):", "if boxed := False:"),
    ("other branches", "hub", "box = a if a and self._boxed(a) else next(", "box = next("),
    ("linked home", "hub", 'Path(os.path.realpath(self.home)) / "boxes"', 'Path(self.home) / "boxes"'),
    ("linked place", "adapters/__init__", 'Path(os.path.realpath(run)) / "empty"', 'run / "empty"'),
    ("own tool", "adapters/codex", 'if self.boxed and kind != "mcpToolCall"', 'if False and kind != "mcpToolCall"'),
    ("one at a time", "hub", "        async with launch.turn:\n", "        if True:\n"),
    ("ends", "hub", "launch.commands.add(task)", "pass"),
    ("back", "verify", "code, tail = await walled(PACK, env, copy, WRITE, (), (tmp,), new / \"rules\", home, (copy,), out)",
     'code, tail = await _execute(["/bin/sh", "-c", PACK], env, copy, WRITE, out=out)'),
    ("back at once", "hub", """                await self._walled()
            except fence.NoFence as e:
                raise git""", """                pass
            except fence.NoFence as e:
                raise git"""),
    ("a hole", "verify", '"index-pack", "--strict", ', '"index-pack", '),
    ("second folder", "verify", 'for place in (own, shared, *(shared / "worktrees").glob("*")):', "for place in (own, shared):"),
    ("half", "verify", 'half := f"tmp_pack_{secrets.token_hex(8)}"', 'half := f"pack-{said}.{end}"'),
    ("two commits", "hub", "if box and not a and sha and (there :=", "if False and (there :="),
    ("in the way", "verify", "        await _free(view, branch)\n        return", "        return"),
    ("in its way", "verify", "await _free(view, branch)  # else its work could not be brought back", "pass"),
    ("starting", "hub", "or self.live and TURBO in (mode, self._mode_of(a)))", ")"),
    ("again", "hub", "self.try_wall()  # the human wants it", "pass  # the human wants it"),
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
        try:
            done = subprocess.run([sys.executable, "-m", "unittest", "tests.fence"], cwd=there, env={**os.environ, "TMPDIR": str(tmp)}, capture_output=True, text=True, timeout=200)
        except subprocess.TimeoutExpired:  # an agent asks, and nobody answers
            return label, ["no end"]
    failed = [line.split()[1] for line in done.stderr.splitlines() if line.startswith(("FAIL: ", "ERROR: "))]
    return label, failed if done.returncode and "Ran " in done.stderr else [done.stderr[-300:]] if done.returncode else []


def main(only):
    if wrong := [label for label, short, old, _ in CASES if (ROOT / "agent_room" / f"{short}.py").read_text().count(old) != 1]:
        sys.exit(f"these fragments do not match exactly once: {wrong}")
    cases = [("nothing changed", "fence", "", ""), *(case for case in CASES if not only or case[0] in only)]
    with ThreadPoolExecutor(int(os.environ.get("MUTATION_JOBS", "1"))) as pool:
        results = []
        for label, failed in pool.map(run, cases):
            print(f"{label}: {', '.join(failed) or '-'}", flush=True)
            results.append((label, failed))
    survived = [label for label, failed in results[1:] if not failed]
    print(f"{len(results) - 1 - len(survived)} noticed; not noticed: {survived}")
    sys.exit(1 if survived or results[0][1] else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
