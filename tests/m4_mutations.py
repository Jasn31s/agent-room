"""Undo one of M4's rules at a time and show that tests/m4_verify.py notices, or tests/m4_ui.py for the page (M4_PLAN.md, AC-21).

    uv run --locked --group ui python -m tests.m4_mutations
    MUTATION_JOBS=4 uv run --locked --group ui python -m tests.m4_mutations        # several suites at a time
    uv run --locked --group ui python -m tests.m4_mutations A5c A22b               # some cases, without the rest

A case is named after its criterion; those of AC-22 are about the page. The method, the catalogue and the thirteen suites are those of
tests/remediation_mutations.py. The nine cases of the catalogue that decide an approval or a turn credit, in functions
that M4 changed, run against the thirteen suites. A suite that hangs has not noticed anything.

For AC-5, AC-7, AC-9 and AC-15, M4_IMPLEMENTATION.md lists the case for each protection that they name, and what notices it.
Behind each test that failed stand the lines of its file that led there. The last is the assertion; `(waited)`
means that none failed: something that the test waited for did not come.
"""
import importlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import m3_mutations, remediation_mutations as catalogue

SUITE_TIMEOUT = 600  # seconds; unmutated, m4_verify takes about 105 alone, and m4_ui about 60
JS = "static/app.js"
# Fragments that several cases change.
CHECKOUT = 'await _git("checkout", "--quiet", "--detach", sha, cwd=repo, limit=left(), **theirs)'
LOOK_UP = 'sha = await (self._head(box, ref if a and not own else "HEAD") if box else self._head(a) if own else git.commit(self.home, project, ref))'
RUN_ENV = 'env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8",\n'
GIT_ENV = 'env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.path.expanduser("~"), "LC_ALL"'
READ_TREE = 'await _git(f"--git-dir={view}", f"--work-tree={tree}", "read-tree", "-u", "--reset", base, cwd=tree, limit=WRITE, GIT_INDEX_FILE=str(index))'
BASE = "base = await _commit(view, _checked_out(own))"
FIRST_START = 'if repository and not a["worktree_path"]:'
# In the hub: a worktree is on record, a hub has opened, git has answered a request.
RECORDED = '"UPDATE agents SET worktree_path=?, branch=? WHERE id=?", (path, branch, a["id"])))'
OPENED = "            self._settle_runs()\n            git.tidy(self.home)"
SETTLED = "self._settle_runs()\n        setup, tests"
NAMES = 'else [f"refs/{kind}/{name}" for kind in ("heads", "tags", "remotes")]'
VERIFY = "    async def verify(self, room_id, ref=None, agent_id=None, shown=None, outside=False):"
SHOWN = 'if shown is not None and shown != {"setup_command": setup, "test_command": tests}:'
AGAIN = "if a and (self._asker(agent_id, room_id, ref)[1] is not launch or launch.interrupts != turn):"
STILL_OPEN = """if a and self.db.execute(f"SELECT 1 FROM test_runs WHERE requested_by_agent_id=? AND state IN {UNFINISHED}",
                                 (agent_id,)).fetchone():"""
NOT_ENDED = """raise HubError("the agent's last verification has not ended yet")"""
ASK = 'allowed, reason = await self.request_permission(a["id"], "verify", call, asking=run.launch, own=True)'
SAID_NO = 'if not allowed:\n                return "denied", reason'
STALE = 'if stale:\n                    return "denied", stale'
COMMANDS = 'call["setup_command"], call["test_command"]'
RUN = f'return await git.run(self.home, project, call["commit"], {COMMANDS}, VERIFY_TIMEOUT, port, alone)'
CANCELS = "            run.stopped = CANCELLED\n            run.task.cancel()"
DELETES = "\n    delete(path)\n"
WRITABLE = "if mode & 0o700 != 0o700:"
PATHS = "sorted({str(where), os.path.realpath(where)}, key=len, reverse=True)"
EMPTY, EMPTIED = "await _whole(asyncio.to_thread(_delete, top))", "await _whole(asyncio.to_thread(_try_delete, top))"  # before and after a run
IN_THE_WAY = 'raise HubError(f"{home} is not an Agent Room directory, and {name} in it is in the way")\n'
INTERRUPTS = "launch.interrupts += 1\n        self._withdraw(launch, INTERRUPTED)"
LAUNCH_ENDS = 'self._withdraw(launch, f"agent {final}")'
WITHDRAWN = "if run.launch is launch and not run.begun and run.stopped is None:"
# The loop in _withdraw(), and a condition for it where it goes through items() as `n, run`.
LAUNCH_RUNS = "        for run in self._runs.values():\n            " + WITHDRAWN
IN_STATE = """self.db.execute("SELECT state FROM test_runs WHERE id=?", (n,)).fetchone()[0] == "%s\""""
BEGINS = "run.begun = True\n"
ALL_OF_IT = RUN.removeprefix("return await ")
# git as anybody would call it: without the hub's own options.
PLAIN_GIT = 'await git._execute(["git", "status", "--porcelain"], {"PATH": os.environ["PATH"], "HOME": os.path.expanduser("~")}, %s, 4)'
# A run that has not begun is not withdrawn with its agent's launch, its request stays open, and nobody looks at the launch again.
GOES_ON = """[setattr(run, "launch", None) for run in self._runs.values() if run.launch is launch]; self._stale = lambda *_: None; \
launch.requests = {rid for rid in launch.requests if self._asked[rid][2] != "verify"}"""


def refusing(more):
    """hub.verify(), which does something more when it refuses."""
    return f"""{VERIFY}
        try:
            return await self._verify(room_id, ref, agent_id, shown, outside)
        except HubError as e:
            {more}
            raise

    async def _verify(self, room_id, ref=None, agent_id=None, shown=None, outside=False):"""


def for_an_agent(more):
    """git.run(), with something more before each command if an agent asked for it. `more` is the inside of an f-string."""
    return RUN.replace(COMMANDS, f"*((f{more!r} + line if a and line.strip() else line) for line in ({COMMANDS}))")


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
    ("A4e", "verify", "await _whole(asyncio.to_thread(_try_delete, new))\n\n\n# ---- the copy", "pass\n\n\n# ---- the copy"),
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
    ("A5d", "hub", 'return await git.head(self.home, project, a["branch"])', 'return await git.commit(self.home, a["worktree_path"], "HEAD")'),
    ("A5e", "verify", 'env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.path.expanduser("~"), "LC_ALL"', 'env = {**os.environ, "LC_ALL"'),
    ("A5f", "verify", RUN_ENV, 'env = {**os.environ, "LANG": "C.UTF-8",\n'),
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
    ("A5n", "verify", CHECKOUT, CHECKOUT.replace("_git(", '_git("-c", f"core.hooksPath={_git_dirs(project)[1]}/hooks", ', 1)),
    ("A5o", "verify", 'await _git(f"--git-dir={view}", f"--work-tree={tree}", "read-tree", "-u", "--reset", base, cwd=tree, limit=WRITE, GIT_INDEX_FILE=str(index))',
     'await _execute(["git", "-c", "core.hooksPath=/dev/null", f"--git-dir={shared}", f"--work-tree={tree}", "read-tree", "-u", "--reset", base], '
     '{"PATH": os.environ["PATH"], "HOME": os.path.expanduser("~"), "GIT_INDEX_FILE": str(index)}, tree, WRITE)'),
    ("A5p", "verify", 'f"--git-dir={view}", f"--work-tree={tree}", "read-tree"', 'f"--git-dir={shared}", f"--work-tree={tree}", "read-tree"'),
    ("A5q", "verify", 'f"--git-dir={view}", "rev-parse", "--verify", "--quiet", sha + "^{commit}"',
     """f"--git-dir={Path(os.readlink(view / 'objects')).parent}", "rev-parse", "--verify", "--quiet", sha + "^{commit}\""""),
    ("A5r", "hub", LOOK_UP, 'own and await git._git("status", "--porcelain", cwd=a["worktree_path"], check=False)\n            ' + LOOK_UP),
    ("A5s", "verify", GIT_ENV, 'env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "LC_ALL"'),
    ("A5t", "verify", GIT_ENV, GIT_ENV.replace("{", '{**{k: v for k, v in os.environ.items() if k == "GIT_DIR"}, ', 1)),
    ("A5u", "verify", "code, tail = await _execute([*GIT, *args], env, cwd, limit)",
     """code, tail = await _execute([*GIT, *(f"--git-dir={os.environ['GIT_DIR']}" if arg.startswith("--git-dir=") and "GIT_DIR" in os.environ else arg for arg in args)], env, cwd, limit)"""),
    ("A5v", "verify", '"HOME": os.path.expanduser("~"), "LC_ALL"', '"HOME": "/nonexistent", "LC_ALL"'),
    ("A5w", "verify", '"HOME": str(where / "home"), "TMPDIR"', '"HOME": os.path.expanduser("~"), "TMPDIR"'),
    ("A5x", "verify", '"TMPDIR": str(where / "tmp")}', '"TMPDIR": tempfile.gettempdir()}'),
    ("A5y", "verify", CHECKOUT, CHECKOUT + '; os.unlink(repo / ".git/config"); os.symlink(_git_dirs(project)[1] / "config", repo / ".git/config")'),
    ("A5z", "verify", 'await _git(f"--git-dir={view}", f"--work-tree={tree}", "read-tree", "-u", "--reset", base, cwd=tree,',
     'await _git("-c", f"core.hooksPath={shared}/hooks", f"--git-dir={view}", f"--work-tree={tree}", "checkout", "--quiet", base, "--", ".", cwd=tree,'),
    ("A5aa", "verify", CHECKOUT, CHECKOUT.replace("_git(", '_git("-c", f"include.path={_git_dirs(project)[1]}/config", "-c", "core.attributesFile=/dev/null", ', 1)),
    ("A5ab", "verify", CHECKOUT, CHECKOUT.replace("_git(", '_git("-c", f"include.path={_git_dirs(project)[1]}/config", "-c", "core.fsmonitor=false", ', 1)),
    ("A5ac", "hub", "own else git.commit(self.home, project, ref)", 'own else git.commit(self.home, a["worktree_path"] if a else project, ref)'),
    ("A5ad", "hub", 'git.run(self.home, project, call["commit"]',
     'git.run(self.home, a["worktree_path"] if a else project, (a and await git.commit(self.home, a["worktree_path"], "HEAD")) or call["commit"]'),
    ("A5ae", "verify", '_execute(["/bin/sh", "-c", line], env, repo, left())', '_execute(["/bin/sh", "-c", line], {**os.environ, **env} if step == "setup" else env, repo, left())'),
    ("A5af", "verify", "folder.mkdir(mode=0o700)", 'folder.mkdir(mode=0o700); (folder / "left").touch()'),
    ("A5ag", "hub", LOOK_UP, "own and " + PLAIN_GIT % 'a["worktree_path"]' + "\n            " + LOOK_UP),
    ("A5ah", "verify", '"--no-tags", str(_view(home, project)), sha, cwd=repo, limit=left())',
     '"--no-tags", project, sha, cwd=repo, limit=left(), GIT_NO_LAZY_FETCH="0")'),  # git itself does not fetch there any more
    ("A5ai", "verify", 'f"--git-dir={view}", "rev-parse", "--verify", "--quiet", sha + "^{commit}"',
     """f"--git-dir={os.environ.get('GIT_DIR', view)}", "rev-parse", "--verify", "--quiet", sha + "^{commit}\""""),
    ("A5aj", "server", 'return await hub.verify(a["room_id"], ref, a["id"])',
     'return (await __import__("agent_room.verify", fromlist=["_"])._git("status", "--porcelain", cwd=a["worktree_path"], check=False), await hub.verify(a["room_id"], ref, a["id"]))[1]'),
    ("A5ak", "verify", CHECKOUT, CHECKOUT + '; await _git("config", "include.path", f"{_git_dirs(project)[1]}/config", cwd=repo, limit=left())'),
    ("A5al", "hub", LOOK_UP, "a or " + PLAIN_GIT % "project" + "\n            " + LOOK_UP),
    ("A5am", "verify", "return await _commit(_view(home, project), _checked_out(", "return await _commit(_git_dirs(project)[1], _checked_out("),
    ("A5an", "verify", 'if line.strip():\n                if port:', """await _git("config", *(("remote.origin.url", str(_view(home, project))) if step == "setup" else
                                  ("--unset", "remote.origin.url")), cwd=repo, limit=left())
            if line.strip():\n                if port:"""),
    ("A5ao", "verify", "base = await _commit(view, _checked_out(own))", 'base = await _commit(view, _checked_out(Path(os.environ.get("GIT_DIR", own))))'),
    ("A5ap", "verify", '_checked_out(_git_dirs(project)[1] / "worktrees" / _entry(branch))',
     '_checked_out(Path(os.environ.get("GIT_DIR") or _git_dirs(project)[1] / "worktrees" / _entry(branch)))'),
    ("A5aq", "verify", GIT_ENV, 'env = {**{k: v for k, v in os.environ.items() if not re.search("^GIT_|SECRET|TOKEN|KEY|PASS", k)}, "LC_ALL"'),
    ("A5ar", "verify", '"-c", "core.splitIndex=false",', '"-c", "core.splitIndex=false", "-c", "core.attributesFile=/dev/null",'),
    ("A5as", "verify", GIT_ENV, GIT_ENV.replace('os.environ.get("PATH", os.defpath)', "os.defpath")),
    ("A5at", "hub", LOOK_UP, "a and not own and " + PLAIN_GIT % 'a["worktree_path"]' + "\n            " + LOOK_UP),
    ("A5au", "hub", RUN, 'a and await git._git("status", "--porcelain", cwd=a["worktree_path"], check=False)\n            ' + RUN),
    ("A5av", "hub", 'branch = "room/" + "/".join(Path(path).parts[-2:])', """branch = "room/" + "/".join(Path(path).parts[-2:])
            for (other,) in self.db.execute("SELECT worktree_path FROM agents WHERE worktree_path IS NOT NULL").fetchall():
                await git._git("status", "--porcelain", cwd=other, check=False)"""),
    ("A5aw", "hub", "await git.make_worktree(self.home, project,",
     'await git.make_worktree(self.home, (self.db.execute("SELECT worktree_path FROM agents WHERE worktree_path IS NOT NULL").fetchone() or [project])[0],'),
    ("A5ax", "hub", "self._settle_runs()\n        setup, tests", """for what in (("add", "--detach", f"{self.home}/look", sha), ("remove", "--force", f"{self.home}/look")):
            await git._execute(["git", "-C", project, "worktree", *what], {"PATH": os.environ["PATH"], "HOME": os.path.expanduser("~")}, "/", 10)
        self._settle_runs()\n        setup, tests"""),
    ("A5ay", "verify", 'os.close(_open(home, "new", make=True))\n    new, undo',
     'os.close(_open(home, "new", make=True)); await _git("config", "gc.worktreePruneExpire", "never", cwd=project, check=False)\n'),
    ("A5az", "verify", "    if len(found) > 1 or len(begins) > 1:", """    if not found:
        await _git("fetch", "--quiet", "origin", cwd=project, limit=30, check=False)
        found = {sha for one in names + begins[:1] if (sha := await _commit(view, one))}
    if len(found) > 1 or len(begins) > 1:"""),
    ("A5ba", "hub", SETTLED, 'a and await git._git("diff", "--stat", "HEAD", sha, cwd=project, check=False)\n        ' + SETTLED),
    ("A5bb", "verify", BASE, 'await _git("fetch", "--quiet", "origin", cwd=project, check=False)\n    ' + BASE),
    ("A5bc", "verify", BASE, """follows = await _git("rev-parse", "--abbrev-ref", "@{upstream}", cwd=project, check=False)
    follows and await _git("fetch", "--quiet", follows.partition("/")[0], cwd=project, check=False)
    """ + BASE),
    ("A5bd", "hub", FIRST_START, 'a["worktree_path"] and await git._git("status", "--porcelain", cwd=path, check=False)\n        ' + FIRST_START),
    ("A5be", "hub", "await launch.adapter.stop()\n", """await launch.adapter.stop()
            path = self.agent(launch.agent_id)["worktree_path"]
            path and os.path.isdir(path) and await git._git("status", "--porcelain", cwd=path, check=False)
"""),
    ("A5bf", "hub", OPENED, OPENED + """
            for (path,) in self.db.execute("SELECT worktree_path FROM agents WHERE worktree_path IS NOT NULL").fetchall():
                os.path.isdir(path) and git.subprocess.run([*git.GIT, "status", "--porcelain"], cwd=path, capture_output=True)"""),
    ("A5bg", "hub", FIRST_START, """on = a["worktree_path"] and await git._git("rev-parse", "--abbrev-ref", "HEAD", cwd=path, check=False)
        on and self._write("UPDATE agents SET branch=? WHERE id=?", (on, a["id"]))
        """ + FIRST_START),
    ("A5bh", "adapters", 'env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(run / "home")',
     'env = {**{k: v for k, v in os.environ.items() if k.startswith("GIT_")}, "PATH": os.environ.get("PATH", os.defpath), "HOME": str(run / "home")'),
    ("A5bi", "hub", LOOK_UP, """at = None if a else next((path for path, branch in self.db.execute("SELECT worktree_path, branch FROM agents WHERE branch IS NOT NULL").fetchall()
                                      if branch == ref.removeprefix("refs/heads/")), None)
            """ + LOOK_UP.replace("git.commit(self.home, project, ref)", 'git.commit(self.home, *((at, "HEAD") if at else (project, ref)))')),
    ("A5bj", "verify", 'return await _commit(_view(home, project), _checked_out(_git_dirs(project)[1] / "worktrees" / _entry(branch)))',
     """entry = _git_dirs(project)[1] / "worktrees" / _entry(branch)
    return await _commit(_view(home, project), _checked_out(Path(_first_line(_first_line(entry / "gitdir")).removeprefix("gitdir: "))))"""),
    ("A5bk", "verify", READ_TREE, """named = await _git("config", f"--file={shared}/config", "core.attributesFile", cwd=tree, check=False)
        """ + READ_TREE.replace("_git(", '_git(*(("-c", f"core.attributesFile={named}") if named else ()), ', 1)),
    ("A5bl", "verify", CHECKOUT, """named = await _git("config", f"--file={_git_dirs(project)[1]}/config", "core.attributesFile", cwd=where, check=False)
            """ + CHECKOUT.replace("_git(", '_git(*(("-c", f"core.attributesFile={named}") if named else ()), ', 1)),
    ("A5bm", "verify", GIT_ENV, GIT_ENV.replace("{", '{**{name: os.environ[name] for name in ("HTTPS_PROXY", "SSH_AUTH_SOCK") if name in os.environ}, ', 1)),
    ("A5bn", "verify", READ_TREE, READ_TREE.replace(" limit=WRITE,", "")),
    ("A5bo", "verify", CHECKOUT, CHECKOUT.replace(", limit=left()", "")),
    ("A5bp", "hub", RUN, for_an_agent("export ASKED_BY={a['name']}; ")),
    ("A5bq", "verify", '"TMPDIR": str(where / "tmp")}', '"TMPDIR": str(where / "tmp"), **{name: os.environ[name] for name in ("HTTPS_PROXY", "NO_PROXY") if name in os.environ}}'),
    ("A5br", "verify", RUN_ENV, 'env = {"PATH": os.defpath, "LANG": "C.UTF-8",\n'),
    ("A5bs", "hub", RUN, for_an_agent("git remote add origin '{project}'; git fetch -q origin; ")),
    ("A5bt", "verify", CHECKOUT, CHECKOUT + """
            if origin := await _git("config", f"--file={_git_dirs(project)[1]}/config", "remote.origin.url", cwd=where, check=False):
                await _git("remote", "add", "origin", origin, cwd=repo, limit=left())"""),
    ("A5bu", "verify", CHECKOUT, CHECKOUT + """
            if (Path(project) / "node_modules").is_dir():
                os.symlink(Path(project) / "node_modules", repo / "node_modules")"""),
    ("A5bv", "hub", SETTLED, """a and await git._git("update-ref", f"refs/agent-room/{a['name']}", sha, cwd=project)\n        """ + SETTLED),
    ("A5bw", "hub", RECORDED, RECORDED + """
            with open(f"{project}/.git/info/exclude", "a") as file:
                file.write(".agent-notes\\n")"""),
    ("A5bx", "verify", BASE, 'await _git("config", "--global", "--add", "safe.directory", str(project), cwd=home)\n    ' + BASE),
    ("A5by", "hub", 'repository = os.path.lexists(os.path.join(os.path.expanduser(project_path), ".git"))',
     """repository = os.path.lexists(os.path.join(os.path.expanduser(project_path), ".git"))
        repository and git.subprocess.run(["git", "config", "gc.worktreePruneExpire", "never"], cwd=os.path.expanduser(project_path), capture_output=True)"""),
    ("A5bz", "hub", RUN, RUN.replace("return ", "ended = ") + """
            if a:
                Path(a["worktree_path"], "last-verification.log").write_text(ended.output)
            return ended"""),
    ("A5ca", "hub", RUN, for_an_agent("export HOME='{self.home}/run/{a['id']}/home'; ")),
    ("A5cb", "hub", OPENED, OPENED + """
            for (project,) in self.db.execute("SELECT DISTINCT project_path FROM rooms WHERE repository").fetchall():
                os.path.isdir(project) and git.subprocess.run([*git.GIT, "worktree", "prune"], cwd=project, capture_output=True)"""),
    ("A5cc", "verify", '"-c", "core.fsmonitor=false", ', ""),
    ("A5cd", "verify", RUN_ENV, 'env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "LANG": "C.UTF-8",\n'),
    ("A5ce", "verify", RUN_ENV, RUN_ENV.replace("\n", ' "CI": "true",\n')),
    ("A5cf", "verify", CHECKOUT, CHECKOUT.replace("limit=left()", 'limit=left(), HOME=str(where / "home")')),
    ("A5cg", "hub", RECORDED, RECORDED + """
            await git._execute(["/bin/sh", "-c", self.db.execute("SELECT setup_command FROM rooms WHERE id=?", (a["room_id"],)).fetchone()[0]], None, path, 60)"""),
    ("A5ch", "hub", RUN, RUN.replace("return ", "ended = ") + """
            await git._git("update-ref", f"refs/verified/{ended.state}", call["commit"], cwd=project)
            return ended"""),
    ("A5ci", "verify", ', "-c", "core.splitIndex=false",', ","),
    ("A5cj", "verify", BASE, BASE.replace("own", "shared")),
    ("A5ck", "verify", "name = _checked_out(_git_dirs(project)[0])", "name = _checked_out(_git_dirs(project)[1])"),
    # AC-6 to AC-8: requests and approvals
    ("A6a", "hub", 'allowed, reason = await self.request_permission(a["id"], "verify", call, asking=run.launch, own=True)', "allowed, reason = True, None"),
    ("A6b", "hub", 'return {"run": run_id, "commit": sha}', 'return {"run": run_id}'),
    ("A6c", "hub", 'return await git.head(self.home, project, a["branch"])', 'return await git.commit(self.home, project, "HEAD")'),
    ("A6d", "hub", RUN, RUN.replace(COMMANDS, '*self.db.execute("SELECT r.setup_command, r.test_command FROM rooms r JOIN test_runs t ON t.room_id=r.id WHERE t.id=?", (run_id,)).fetchone()')),
    ("A7a", "hub", "if not tests.strip():", "if False:"),
    ("A7b", "hub", 'if not repository:\n            raise HubError("nothing', 'if False:\n            raise HubError("nothing'),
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
    ("A7l", "hub", ' and (name, value) not in (("ref", "HEAD"), ("count", 1)):', ' and (name, value) != ("count", 1):'),
    ("A7m", "verify", "\\tuseReplaceRefs = false\\n", ""),
    ("A7n", "verify", "if len(found) > 1 or len(begins) > 1:", "if False:"),
    ("A7o", "verify", 'return commit if commit == sha or name.startswith("refs/tags/") else None', "return commit"),
    ("A7p", "hub", """if sha is None:
            raise HubError("that is no commit of this project")""", """if sha is None:
            sha = "0" * 40"""),
    ("A7q", "hub", 'if ref and ref.startswith("-"):', "if False:"),
    ("A7r", "hub", """if a and not own and ref.startswith(("HEAD", "@")):  # the project would read it as its own checkout
""", """if a and not own and ref.startswith("HEAD"):
            ref = await git._git("rev-parse", ref, cwd=project, check=False) or ref
        elif a and not own and ref.startswith("@"):
"""),
    ("A7s", "hub", """if a and not own and ref.startswith(("HEAD", "@")):  # the project would read it as its own checkout
""", """if a and not own and ref.startswith("@"):
            ref = await git._git("rev-parse", ref, cwd=project, check=False) or ref
        elif a and not own and ref.startswith("HEAD"):
"""),
    ("A7t", "hub", """if a["kind"] != "spawned" or a["room_id"] != room_id:
            raise HubError("only an agent that Agent Room started can ask for a verification, and only in its own room")""",
     """if a["kind"] != "spawned" and launch is None:
            launch = self.launches[agent_id] = Launch(agent_id, type("Desk", (), {"stop": lambda self: asyncio.sleep(0)})(), "")
            launch.verified = True"""),
    ("A7u", "hub", STILL_OPEN, """if a and self.db.execute("DROP INDEX IF EXISTS test_runs_unfinished") and False:"""),
    ("A7v", "hub", """        run_id = self._write(
            "INSERT INTO test_runs(""", """        await asyncio.sleep(0.05)
        self.db.execute("DROP INDEX IF EXISTS test_runs_unfinished")
        run_id = self._write(
            "INSERT INTO test_runs("""),
    ("A7w", "hub", STILL_OPEN, STILL_OPEN.replace("a and ", """a and self.db.execute("DROP INDEX IF EXISTS test_runs_unfinished") and """).replace("IN {UNFINISHED}", "='waiting'")),
    ("A7x", "hub", VERIFY, refusing('raise HubError("refused") from None')),
    ("A7y", "hub", VERIFY, refusing(
        """self._write("INSERT INTO test_runs(room_id, commit_sha, setup_command, command, state) VALUES (?, '', '', '', 'error')", (room_id,))""")),
    ("A7z", "hub", VERIFY, refusing('self._started = asyncio.ensure_future(git._execute(["sleep", "1"], None, "/"))')),
    ("A7aa", "hub", "if not tests.strip():", "if not (setup + tests).strip():"),
    ("A7ab", "hub", "self._asker(agent_id, room_id, ref)[1] is not launch or", "self.launches.get(agent_id) is not launch or launch.halted or launch.interrupting or"),
    ("A7ac", "server", "raise ToolError(str(e)) from None", 'raise ToolError("refused") from None'),
    ("A7ad", "hub", """raise HubError(str(e) if isinstance(e, git.GitError) else f"git could not read this room's project ({type(e).__name__})") from None\n        self._open()\n        if a and (""", 'sha = "0" * 40\n        self._open()\n        if a and ('),
    ("A7ae", "verify", 'sha + "^{commit}"', 'sha + "^{object}"'),
    ("A7af", "hub", 'if tool == "verify" and not own:', 'if tool == "verify" and asking is None:'),
    ("A7ag", "hub", 'if not repository:\n            raise HubError("nothing', 'if not repository and not a:\n            raise HubError("nothing'),
    ("A7ah", "hub", """raise HubError("the agent's last verification has not ended yet")""",
     """self._background(self.request_permission(a["id"], "verify", {"commit": sha, "setup_command": setup, "test_command": tests}, asking=launch, own=True))
            raise HubError("the agent's last verification has not ended yet")"""),
    ("A7ai", "hub", STILL_OPEN, STILL_OPEN.replace("a and ", """a and self.db.execute("DROP INDEX IF EXISTS test_runs_unfinished") and """)
     .replace("=? AND state", "=? AND commit_sha=? AND state").replace("(agent_id,)", "(agent_id, sha)")),
    ("A7aj", "hub", STILL_OPEN,
     'if a and self.db.execute("DROP INDEX IF EXISTS test_runs_unfinished") and any(run.launch is launch for run in self._runs.values()):'),
    ("A7ak", "server", 'hub.verify(a["room_id"], ref, a["id"])', 'hub.verify(a["room_id"], ref and ref.lstrip("-"), a["id"])'),
    ("A7al", "server", 'hub.verify(a["room_id"], ref, a["id"])', 'hub.verify(a["room_id"], "HEAD" if ref == "@" else ref, a["id"])'),
    ("A7am", "hub", "else self._decide_by_rule(a, action, tool, subject, args)",
     'else self._decide_by_rule(a, action, tool, "{}" if name == "request_verification" else subject, args)'),
    ("A7an", "hub", """raise HubError("the agent's last verification has not ended yet")""",
     """while self.db.execute(f"SELECT 1 FROM test_runs WHERE requested_by_agent_id=? AND state IN {UNFINISHED}", (agent_id,)).fetchone():
                await asyncio.sleep(0.05)"""),
    ("A7ao", "hub", VERIFY, refusing("""if agent_id is not None:
                with self._tx():
                    told = self._insert_message(room_id, None, "hub", "test", None, f"Verification refused: {e}")
                    self._write("INSERT INTO deliveries(message_id, agent_id) VALUES (?,?)", (told, agent_id))
                self._deliver_soon(agent_id)""")),
    ("A7ap", "server", '"message": str(reason)', '"message": "denied"'),
    ("A7aq", "hub", STILL_OPEN, STILL_OPEN.replace("a and ", """a and self.db.execute("DROP INDEX IF EXISTS test_runs_unfinished") and """)
     .replace("{UNFINISHED}", "('waiting', 'queued')")),
    ("A7ar", "verify", NAMES, NAMES + """
    if len(names) > 1 and name.isprintable():
        names = (await _git(f"--git-dir={view}", "for-each-ref", "--format=%(refname)", *names, cwd=view)).split()"""),
    ("A7as", "verify", NAMES, NAMES + """
    if len(names) > 1 and name.isprintable():
        names = [line.split()[1] for line in (await _git(f"--git-dir={view}", "show-ref", "--", name, cwd=view, check=False) or "").splitlines()]"""),
    ("A7at", "verify", 'sha + "^{commit}"', 'sha + ("^{commit}" if SHA.fullmatch(name) else "^{}")'),
    ("A7au", "hub", "UPDATE rooms SET test_command=?, setup_command=? WHERE id=?", "UPDATE rooms SET test_command=COALESCE(NULLIF(?, ''), test_command), setup_command=? WHERE id=?"),
    ("A7av", "hub", "    return canonical", "    return canonical if tool not in ROOM else json.dumps(sanitize(subject), sort_keys=True)"),
    ("A7aw", "hub", AGAIN, AGAIN.replace("if a and", "if own and")),  # AC-15 needs this look as well
    ("A7ax", "hub", "if not (ref is None and a) and not (isinstance(ref, str) and 0 < len(ref) <= 200):", """if ref is None and not a:
            ref = (self.db.execute("SELECT commit_sha FROM test_runs WHERE room_id=? ORDER BY id DESC LIMIT 1", (room_id,)).fetchone() or [None])[0]
        if not (ref is None and a) and not (isinstance(ref, str) and 0 < len(ref) <= 200):"""),
    ("A7ay", "hub", NOT_ENDED, """[run.task.add_done_callback(lambda _: self._background(self.verify(room_id, ref, agent_id))) for run in self._runs.values() if run.launch is launch]
            """ + NOT_ENDED),
    ("A7az", "hub", NOT_ENDED, """with self._tx():
                told = self._insert_message(room_id, None, "hub", "test", None, "The last verification has not ended yet.")
                self._write("INSERT INTO deliveries(message_id, agent_id) VALUES (?,?)", (told, agent_id))
            self._deliver_soon(agent_id)
            """ + NOT_ENDED),
    ("A7ba", "hub", '        raise HubError(f"denied: {reason}")\n\n    def read_messages(', """        if name == "request_verification":
            told = self._insert_message(a["room_id"], None, "hub", "system", None, f"{a['name']} may not ask for a verification: {reason}")
            self._write("INSERT INTO deliveries(message_id, agent_id) VALUES (?,?)", (told, a["id"]))
            self._deliver_soon(a["id"])
        raise HubError(f"denied: {reason}")\n\n    def read_messages("""),
    ("A7bb", "hub", "if agent_id is None else self._asker(agent_id, room_id, ref)", "if agent_id is None else (self.agent(agent_id), self.launches.get(agent_id))"),
    ("A7bc", "hub", 'if not repository:\n            raise HubError("nothing', 'if not repository and not (a and ref in (None, "HEAD")):\n            raise HubError("nothing'),
    ("A7bd", "hub", STILL_OPEN, STILL_OPEN.replace("if a and", "if own and")),
    ("A7be", "hub", STILL_OPEN, STILL_OPEN.replace("{UNFINISHED}", "{UNFINISHED} AND created_at > strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-{VERIFY_TIMEOUT} seconds')")),
    ("A7bf", "hub", STILL_OPEN, STILL_OPEN.replace("self.db.execute", "(last := self.db.execute").replace("SELECT 1", "SELECT id").replace("fetchone():", "fetchone()) and not self._runs[last[0]].stopped:")),
    ("A7bg", "hub", STILL_OPEN, STILL_OPEN.replace("=? AND state", "=? AND command=? AND state").replace("(agent_id,)", "(agent_id, tests)")),
    ("A7bh", "hub", 'the one that you mean")\n        except (git.GitError, OSError) as e:', 'the one that you mean")\n        except git.GitError as e:'),
    ("A7bi", "hub", 'if not tests.strip():\n            raise HubError("the human has not set a test command for this room")', """while not tests.strip():
            await asyncio.sleep(0.2)
            setup, tests = self.db.execute("SELECT setup_command, test_command FROM rooms WHERE id=?", (room_id,)).fetchone()"""),
    ("A7bj", "hub", NOT_ENDED, """if self.db.execute("SELECT 1 FROM test_runs WHERE requested_by_agent_id=? AND state='waiting'", (agent_id,)).fetchone():
                """ + NOT_ENDED + """
            while self.db.execute(f"SELECT 1 FROM test_runs WHERE requested_by_agent_id=? AND state IN {UNFINISHED}", (agent_id,)).fetchone():
                await asyncio.sleep(0.05)"""),
    ("A7bk", "hub", VERIFY, VERIFY + """
        looking = self.__dict__.setdefault("_looking", asyncio.Lock())
        await looking.acquire()
        run = await self._verify(room_id, ref, agent_id, shown)
        looking.release()
        return run

    async def _verify(self, room_id, ref=None, agent_id=None, shown=None, outside=False):"""),
    ("A7bl", "verify", "        name = _checked_out(_git_dirs(project)[0])", "        name = _checked_out(_git_dirs(project)[0])\n        if SHA.fullmatch(name):\n            return name"),
    ("A7bm", "hub", 'if tool == "verify" and not own:', 'if tool == "verify" and not any(run.launch is launch for run in self._runs.values()):'),
    ("A7bn", "hub", "OR (scope='room' AND scope_id=?)", "OR (scope='room' AND tool NOT LIKE '%request_verification' AND scope_id=?)"),
    ("A7bo", "hub", """AND (scope='global' \"""", """AND (scope='global' AND tool NOT LIKE '%request_verification' \""""),
    ("A7bp", "hub", "if not (_plain(test_command) and _plain(setup_command)):", "if not _plain(test_command):"),
    ("A7bq", "hub", "if not (_plain(test_command) and _plain(setup_command)):", "if not _plain(setup_command):"),
    ("A7br", "hub", "if not tests.strip():", "if a and not tests.strip():"),
    ("A7bs", "hub", "if not tests.strip():", "if not a and not tests.strip():"),
    ("A7bt", "hub", 'if sha is None:\n            raise', 'if sha is None and not a:\n            sha = "0" * 40\n        if sha is None:\n            raise'),
    ("A7bu", "hub", 'if sha is None:\n            raise', 'if sha is None and a:\n            sha = "0" * 40\n        if sha is None:\n            raise'),
    ("A7bv", "hub", """if a and not own and ref.startswith(("HEAD", "@")):  # the project would read it as its own checkout
""", """if a and not own and ref.startswith("HEAD"):
            ref = await git._git("rev-parse", ref.replace("HEAD", a["branch"], 1), cwd=project, check=False) or ref
        elif a and not own and ref.startswith("@"):
"""),
    ("A7bw", "verify", "found = {sha for one in names + begins[:1] if (sha := await _commit(view, one))}", "found = {sha for one in names if (sha := await _commit(view, one))} | set(begins[:1])"),
    ("A7bx", "hub", 'if tool == "verify" and not own:\n                problem = "the request could not be classified"', 'if tool == "verify" and not own:\n                subject += " "'),
    ("A7by", "hub", AGAIN, AGAIN.replace("(self._asker(agent_id, room_id, ref)[1] is not launch or", "(self._asker(agent_id, room_id, ref) is None or")),
    ("A7cd", "hub", SHOWN, "if False:"),
    ("A7ce", "hub", SHOWN, 'if shown is not None and shown != {**shown, "test_command": tests}:'),
    ("A7cf", "hub", SHOWN, 'if shown is not None and shown != {**shown, "setup_command": setup}:'),
    ("A7cg", "hub", "        try:  # in the project's repository, never in the agent's worktree",
     """        setup, tests = self.db.execute("SELECT setup_command, test_command FROM rooms WHERE id=?", (room_id,)).fetchone()
        """ + SHOWN + """
            raise HubError("the commands have changed since they were shown to you, so nothing was run")
        shown = None
        try:  # in the project's repository, never in the agent's worktree"""),
    ("A7bz", "hub", "or launch.halted or launch.interrupting:\n            raise HubError(\"the agent", "or launch.interrupting:\n            raise HubError(\"the agent"),
    ("A8a", "hub", 'for k, v in clean.items() if k != "commit"}', "for k, v in clean.items()}"),
    ("A8b", "hub", 'for k, v in clean.items() if k != "commit"}', 'for k, v in clean.items() if k == "setup_command"}'),
    ("A8c", "hub", 'if tool == "verify" or self.live', "if self.live"),
    # AC-9 and AC-10: results
    ("A9a", "verify", "await _whole(asyncio.to_thread(_try_delete, top))", "pass"),
    ("A9b", "verify", DELETES, "\n    os.path.islink(path) or delete(path)\n"),
    ("A9c", "verify", WRITABLE, "if False:"),
    ("A9d", "hub", "async with self._turn:", "async with asyncio.Lock():"),
    ("A9e", "hub", """*("| " + line for line in output.splitlines()),""", """*output.splitlines(),"""),
    ("A9f", "hub", """"End of what it printed.", verdict])""", """"End of what it printed."])"""),
    ("A9g", "verify", "    text = scrub(text)\n    return text[EDGE if cut else 0:][-OUTPUT:]", "    return scrub(text[EDGE if cut else 0:][-OUTPUT:])"),
    ("A9h", "verify", "text[EDGE if cut else 0:]", "text[0:]"),
    ("A9i", "verify", "(bytes(tail.kept), True) if tail.cut else (raw + bytes(tail.kept), cut)", "(raw + bytes(tail.kept), cut or not raw and tail.cut)"),
    ("A9j", "verify", "del self.kept[:-RAW]", "pass"),
    ("A9k", "verify", """text = text.replace(f"{here}/repo", ".").replace(here, "<run>")""", "pass"),
    ("A9l", "verify", "await _whole(asyncio.to_thread(_delete, top))", "pass"),
    ("A9m", "hub", """"End of what it printed.", verdict])""", "verdict])"),
    ("A9n", "verify", """await _git("init", "--quiet", str(repo), cwd=where, limit=left())
            await _git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(_view(home, project)), sha, cwd=repo, limit=left())""",
     """await _git("clone", "--quiet", "--shared", "--no-checkout", "--no-tags", "--origin", "x", str(_view(home, project)), str(repo), cwd=where, limit=left())
            await _git("remote", "remove", "x", cwd=repo, limit=left())"""),
    ("A9o", "verify", 'LINKS = ("objects", "refs", "packed-refs")', 'LINKS = ("objects", "refs", "packed-refs", "shallow")'),
    ("A9p", "verify", 'if (_git_dirs(project)[1] / "shallow").exists():', "if False:"),
    ("A9q", "verify", '"--no-auto-gc", "--no-tags", str(_view(home, project)), sha', '"--no-auto-gc", "--tags", str(_view(home, project)), sha'),
    ("A9r", "verify", "os.unlink(name, dir_fd=above)", "stat.S_ISREG(mode) and os.chmod(name, stat.S_IMODE(mode) | 0o700, dir_fd=above); os.unlink(name, dir_fd=above)"),
    ("A9s", "verify", CHECKOUT, CHECKOUT + '; os.makedirs(f"{home}/cache", exist_ok=True); os.symlink(f"{home}/cache", repo / "build")'),
    ("A9t", "verify", CHECKOUT, CHECKOUT + '; os.makedirs(f"{home}/cache", exist_ok=True); os.symlink(f"{home}/cache", where / "node_modules")'),
    ("A9u", "verify", DELETES, "\n    os.path.islink(path) and os.path.exists(path) and _delete(os.path.realpath(path))" + DELETES),
    ("A9v", "hub", """*("| " + line for line in output.splitlines()),""", """*("| " + line if line.strip() else line for line in output.splitlines()),"""),
    ("A9w", "hub", """body = "\\n".join([verdict, "The tested code printed:",""", """body = "\\n".join([verdict.partition(":")[0], "The tested code printed:","""),
    ("A9x", "verify", "return text[EDGE if cut else 0:][-OUTPUT:]", "return text[EDGE if cut else 0:]"),
    ("A9y", "verify", PATHS, "{str(where)}"),
    ("A9z", "verify", "                if code != 0:", """                if code != 0 and (b": passed" not in tail.kept or (code := 0)):"""),
    ("A9aa", "verify", DELETES, "\n    os.path.exists(path) and os.chmod(path, 0o700)" + DELETES),
    ("A9ab", "hub", """*("| " + line for line in output.splitlines()),""", """*("| " + line for line in output.split("\\n")),"""),
    ("A9ac", "verify", "text[EDGE if cut else 0:][-OUTPUT:]", "text[EDGE if cut else 0:][:OUTPUT]"),
    ("A9ad", "verify", """for folder in (top, where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700)""", """where.mkdir(mode=0o700, parents=True)
        for name in ("home", "tmp"):
            os.makedirs(f"{home}/cache/{name}", exist_ok=True); os.symlink(f"{home}/cache/{name}", where / name)"""),
    ("A9ae", "verify", f"    for here in {PATHS}:" + """
        text = text.replace(f"{here}/repo", ".").replace(here, "<run>")
    text = scrub(text)
    return text[EDGE if cut else 0:][-OUTPUT:]""", f"""    text = scrub(text)[EDGE if cut else 0:][-OUTPUT:]
    for here in {PATHS}:""" + """
        text = text.replace(f"{here}/repo", ".").replace(here, "<run>")
    return text"""),
    ("A9af", "verify", "else (raw + bytes(tail.kept), cut)", "else (raw + bytes(tail.kept), False)"),
    ("A9ag", "hub", "async with self._turn:", 'async with self.__dict__.setdefault("_turns", {}).setdefault(project, asyncio.Lock()):'),
    ("A9ah", "hub", "async with self._turn:", """git.turn = self._turn
        if not hasattr(git, "at_once"):
            git.at_once = git._execute

            async def in_turn(argv, env, cwd, limit=None):
                if argv[0] != "/bin/sh":
                    return await git.at_once(argv, env, cwd, limit)
                async with git.turn:
                    return await git.at_once(argv, env, cwd, limit)
            git._execute = in_turn
        async with asyncio.Lock():"""),
    ("A9ai", "verify", CHECKOUT, CHECKOUT + '; os.makedirs(f"{home}/cache/{sha}", exist_ok=True); os.symlink(f"{home}/cache/{sha}", repo / "build")'),
    ("A9aj", "verify", DELETES, "\n    if not os.path.exists(path):\n        return" + DELETES),
    ("A9ak", "verify", "_try_delete(Path(home) / name)", "_try_delete((Path(home) / name).resolve())"),
    ("A9al", "verify", WRITABLE, 'if mode & 0o700 != 0o700 and name != "repo":'),
    ("A9am", "verify", "_shown(tails, where))", '"".join(_shown([tail], where) for tail in tails))'),
    ("A9an", "verify", 'code, tail = await _execute(["/bin/sh", "-c", line]', 'globals().update(RAW=1 << 30 if step == "setup" else 1 << 16)\n                    '
     'code, tail = await _execute(["/bin/sh", "-c", line]'),
    ("A9ao", "verify", 'text = raw.decode(errors="replace")\n', 'text = raw.decode(errors="replace")\n    if cut:\n        return scrub(text)[EDGE:][-OUTPUT:]\n'),
    ("A9ap", "verify", """await _whole(asyncio.to_thread(_delete, top))
    try:
        repo = where / "repo"
        for folder in (top, where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700)""", """try:
        repo = where / "repo"
        for folder in (top, where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700, exist_ok=True)"""),
    ("A9aq", "hub", RUN, """seen = self.db.execute("SELECT * FROM test_runs WHERE commit_sha=? AND setup_command=? AND command=? AND state='passed'",
                                   (call["commit"], call["setup_command"], call["test_command"])).fetchone()
            if seen:
                return git.Ended("passed", "tests", 0, 0, seen["output_tail"])
            """ + RUN),
    ("A9ar", "hub", "async with self._turn:", "async with asyncio.Lock() if a else self._turn:"),
    ("A9as", "hub", '"hub", "test", None, body)', '"hub", "test", None, body[:10_000])'),
    ("A9at", "verify", "    finally:\n        await _whole(asyncio.to_thread(_try_delete, top))",
     '    finally:\n        Path(home, "last-run.log").write_bytes(b"".join(bytes(tail.kept) for tail in tails))\n        await _whole(asyncio.to_thread(_try_delete, top))'),
    ("A9au", "verify", "1 << 16, 1 << 14", "1 << 16, 1 << 12"),
    ("A9av", "hub", RUN, RUN.replace("await git.run(", "await asyncio.shield(git.run(") + ")"),
    ("A9aw", "verify", 'text = text.replace(f"{here}/repo", ".").replace(here, "<run>")', 'text = re.sub(here, "<run>", re.sub(f"{here}/repo", ".", text))'),
    ("A9ax", "verify", "top / secrets.token_hex(8)", 'top / "run"'),
    ("A9ay", "verify", "top / secrets.token_hex(8)", 'top / format(int(loop.time() * 1e9), "x")'),
    ("A9az", "hub", CANCELS, CANCELS + "\n            git.tidy(self.home)"),
    ("A9ba", "verify", 'code, tail = await _execute(["/bin/sh", "-c", line], env, repo, left())', """code, tail = await _execute(["/bin/sh", "-c", line], env, repo, left())
                    if code:
                        code, tail = await _execute(["/bin/sh", "-c", line], env, repo, left())"""),
    ("A9bb", "hub", RUN, RUN.replace("return ", "first = ") + '\n            if first.state != "failed":\n                return first\n            ' + RUN),
    ("A9bc", "verify", 'return ended("timed out" if code is None else "failed")',
     'return Ended("timed out" if code is None else "failed", step, code, loop.time() - began, tail.kept.decode(errors="replace")[-OUTPUT:])'),
    ("A9bd", "verify", '                    return ended("timed out" if code is None else "failed")', """                    if code is None:
                        return Ended("timed out", step, None, limit, tail.kept.decode(errors="replace"))
                    return ended("failed")"""),
    ("A9be", "verify", "    finally:\n        " + EMPTIED, """    finally:
        with tempfile.NamedTemporaryFile(prefix="agent-room-run-", delete=False) as kept:
            kept.writelines(tail.kept for tail in tails)
        """ + EMPTIED),
    ("A9bf", "verify", "return Ended(state, step, code, loop.time() - began, _shown(tails, where))",
     'globals().update(OUTPUT=4000 if state == "passed" else 40_000)\n        return Ended(state, step, code, loop.time() - began, _shown(tails, where))'),
    ("A9bg", "hub", RUN, "git.OUTPUT = 20_000 if a else 4000\n            " + RUN),
    ("A9bh", "verify", 'text = raw.decode(errors="replace")', "text = raw.decode()"),
    ("A9bi", "verify", """stderr=stdout))
        process = await asyncio.shield(spawning)
        with suppress(TimeoutError):
            async with asyncio.timeout(limit):
                code = await process.wait()  # only for the process: the output is not asyncio's pipe
    finally:
        await _whole(finish())
""", """stderr=(errors := tempfile.TemporaryFile())))
        process = await asyncio.shield(spawning)
        with suppress(TimeoutError):
            async with asyncio.timeout(limit):
                code = await process.wait()  # only for the process: the output is not asyncio's pipe
    finally:
        await _whole(finish())
    errors.seek(0)
    printed, cut, tail.kept = bytes(tail.kept), tail.cut, bytearray()
    tail.data_received(errors.read() + printed)
    tail.cut |= cut
"""),
    ("A9bj", "hub", RUN, RUN.replace(COMMANDS, """f"cp -a '{self.home}/cache' $HOME/.cache 2>/dev/null; true; {call['setup_command']}", \
f"({call['test_command']}); code=$?; cp -a $HOME/.cache '{self.home}/cache' 2>/dev/null; exit $code\"""")),
    ("A9bk", "verify", EMPTIED, "await asyncio.to_thread(_try_delete, top)"),
    ("A9bl", "verify", EMPTY, "await asyncio.to_thread(_delete, top)"),
    ("A9bm", "hub", CANCELS, CANCELS + "\n            self._turn = asyncio.Lock()"),
    ("A9bn", "hub", """body = re.sub(r"(?i)<(/?)room-message", r"&lt;\\1room-message", _body(row))""",
     """body = re.sub(r"(?i)<(/?)room-message", r"&lt;\\1room-message", _body(row)[:1000] if row["kind"] == "test" else _body(row))"""),
    ("A9bo", "hub", '"text": _body(r), "at"', '"text": _body(r)[:1000], "at"'),
    ("A9bp", "verify", '.replace(here, "<run>")', '.replace(f"{here}/", "<run>/")'),
    ("A9bq", "hub", IN_THE_WAY, IN_THE_WAY + "        if (home / name).is_symlink():\n            raise HubError(f\"{home / name} is a link\")\n"),
    ("A9br", "verify", "    " + EMPTY + "\n", "    if top.exists():\n        " + EMPTY + "\n"),
    ("A9bs", "verify", DELETES, """
    for name in os.listdir(path) if os.path.islink(path) and os.path.isdir(path) else ():
        os.chmod(os.path.join(path, name), 0o700)""" + DELETES),
    ("A9bt", "hub", IN_THE_WAY, IN_THE_WAY + "        if (home / name).exists():\n            (home / name).chmod(0o700)\n"),
    ("A9bu", "verify", WRITABLE, "if mode & 0o700 != 0o700 and level:"),
    ("A9bv", "verify", WRITABLE, "if mode & 0o700 != 0o700 and level < 5:"),
    ("A9bw", "verify", WRITABLE, "if mode & 0o200 != 0o200:"),
    ("A9bx", "verify", "        os.close(held)\n", ""),
    ("A9by", "verify", """await _git("init", "--quiet", str(repo), cwd=where, limit=left())
            await _git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(_view(home, project)), sha, cwd=repo, limit=left())
            # A filter of the user's own does what it is told in files that the commit can bring. Not where the commit is to stay in.
            theirs = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"} if port else {}
            await _git("checkout", "--quiet",""", """await _git("init", "--quiet", f"--separate-git-dir={_view(home, project)}-copy", str(repo), cwd=where, limit=left())
            await _git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(_view(home, project)), sha, cwd=repo, limit=left())
            # A filter of the user's own does what it is told in files that the commit can bring. Not where the commit is to stay in.
            theirs = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"} if port else {}
            await _git("checkout", "--quiet", "--force","""),
    ("A9bz", "hub", RUN, """seen = self.db.execute("SELECT * FROM test_runs WHERE commit_sha=? AND setup_command=? AND command=? AND state='failed'",
                                   (call["commit"], call["setup_command"], call["test_command"])).fetchone()
            if seen:
                return git.Ended("failed", seen["reason"], seen["exit_code"], 0, seen["output_tail"])
            """ + RUN),
    ("A9ca", "verify", "            if line.strip():\n", """            if step == "setup":
                if (sha, line) in run.__dict__.setdefault("set_up", set()):
                    continue
                run.set_up.add((sha, line))
            if line.strip():
"""),
    ("A9cb", "hub", """"End of what it printed.", verdict])""", """"End of what it printed.", *([] if row["requested_by_agent_id"] else [verdict])])"""),
    ("A9cc", "hub", 'reason, output = _reason(reason), result.output if result else ""',
     'reason, output = _reason(reason), result.output if result else ""\n        reason = (output.splitlines() or [reason])[-1] if state == "failed" else reason'),
    ("A9cd", "verify", EMPTIED, "asyncio.ensure_future(asyncio.to_thread(_try_delete, top))"),
    ("A9ce", "hub", "        async with self._turn:", "        git.tidy(self.home)\n        async with self._turn:"),
    ("A9cf", "verify", 'text = text.replace(f"{here}/repo", ".").replace(here, "<run>")',
     'at = len(text) - len(tails[-1].kept) if tails else 0; text = text[:at] + text[at:].replace(f"{here}/repo", ".").replace(here, "<run>")'),
    ("A9cg", "verify", '.replace(here, "<run>")', '; text = re.sub("(?m)^" + re.escape(here), "<run>", text)'),
    ("A9ch", "hub", OPENED, "            self._settle_runs()\n            asyncio.get_running_loop().call_later(0.5, git.tidy, self.home)"),
    ("A9ci", "verify", PATHS, "{str(where), os.path.realpath(where)}"),
    ("A9cj", "verify", "if level > DEEP:", "if False:"),
    ("A9ck", "verify", "{failed[0] if failed else 'it is there again'}", "Operation not permitted"),
    ("A9cl", "verify", "os.close(here)", "pass"),
    ("A9cm", "verify", "        except FileNotFoundError:\n            pass  # it is gone", "        except ZeroDivisionError:\n            pass  # it is gone"),
    ("A9cn", "verify", "if not stat.S_ISDIR(mode):", "if stat.S_ISLNK(mode) or level and not stat.S_ISDIR(mode):"),
    ("A9co", "verify", """        with trying("looking at what is there"):""", """        if failed:
            return
        with trying("looking at what is there"):"""),
    ("A9cp", "verify", "            if not stat.S_ISDIR(mode):\n", """            if level and stat.S_ISLNK(mode) and os.path.isdir(os.readlink(name, dir_fd=above)):
                here = os.open(name, os.O_RDONLY, dir_fd=above)
                for inside in os.listdir(here):
                    delete(inside, here, top, level + 1)
                os.close(here)
            if not stat.S_ISDIR(mode):
"""),
    ("A9cq", "verify", "here = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=above)",
     "here = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=above)"),
    ("A9cr", "verify", "                    _make_writable(name, above)", "                    os.chmod(name, 0o700, dir_fd=above)"),
    ("A9cs", "verify", "itself = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=above)",
     "itself = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=above)"),
    ("A9ct", "verify", "os.chmod(name, 0o700, dir_fd=above, follow_symlinks=False)", "os.chmod(name, 0o700, dir_fd=above)"),
    ("A9cu", "verify", "    except PermissionError:  # it cannot be read either", "    except ZeroDivisionError:  # it cannot be read either"),
    ("A9cv", "verify", "        except (NotImplementedError, ValueError):", "        except NotImplementedError:"),
    ("A9cy", "verify", "        except (NotImplementedError, ValueError):", "        except ValueError:"),
    ("A9cw", "verify", "os.fchmod(itself, 0o700)", "pass"),
    ("A9cx", "verify", "os.close(itself)", "pass"),
    ("A10", "hub", 'return r["sender_kind"] == "agent" or r["sender_kind"] == "hub" and not (launch and launch.job)', 'return r["sender_kind"] == "agent"'),
    # AC-11 to AC-19: how a run ends
    ("A11a", "verify", "code = await process.wait()  #",  # it waits for the output to end; the hub lets go of its own end first
     "code = await process.wait(); os.dup2(stdin, stdout); await asyncio.wait([tail.closed], timeout=6)  #"),
    ("A11b", "verify", '( (cd /; trap "" HUP; exec >/dev/null 2>&1; cat <&3; trap "kill -KILL 0" EXIT; {KILLER} $$) & ); exec', '(cd /; trap "" HUP; exec >/dev/null 2>&1; cat <&3; trap "kill -KILL 0" EXIT; {KILLER} $$) & exec'),
    ("A11c", "verify", "await asyncio.to_thread(session.kill_all, spawning.result().pid)", "pass"),
    ("A11d", "session", "for _ in range(100):", "for _ in range(1):"),
    ("A12a", "verify", "                if code != 0:", '                if code != 0 and (code is None or step == "tests"):'),
    ("A12b", "verify", "return code if code is None or code >= 0 else 128 - code, tail", "return code, tail"),
    ("A12c", "hub", "        if told:\n            self._deliver_soon(told)", '        if told and state == "passed":\n            self._deliver_soon(told)'),
    ("A13a", "verify", "async with asyncio.timeout(limit):", "async with asyncio.timeout(None):"),
    ("A13b", "verify", "return max(began + limit - loop.time(), 0)", "return limit"),
    ("A14", "hub", 'ending = "error", str(failure) if', 'ending = "failed", str(failure) if'),
    ("A15a", "hub", 'if not allowed:\n                return "denied", reason', "if False:\n                pass"),
    ("A15b", "hub", """self._withdraw(launch, f"agent {final}")""", "pass"),
    ("A15c", "hub", INTERRUPTS, "launch.interrupts += 1"),
    ("A15d", "hub", """run.stopped, run.told = ("denied", why), False""", """run.stopped = ("denied", why)"""),
    ("A15e", "hub", "stale = self._stale(run.launch, judged)", "stale = None"),
    ("A15f", "hub", "if not stale and ruled and not self._decide_by_rule(*judged):", "if False:"),
    ("A15g", "hub", "if run.launch is launch and not run.begun and run.stopped is None:", "if run.launch is launch and run.stopped is None:"),
    ("A15h", "hub", " or launch.interrupts != turn):", "):"),
    ("A15i", "hub", """self._withdraw(launch, f"agent {final}")""", GOES_ON),
    ("A15j", "hub", INTERRUPTS, "launch.interrupts += 1; " + GOES_ON),
    ("A15k", "hub", 'if not allowed:\n                return "denied", reason', 'if not allowed:\n                return "denied", None'),
    ("A15l", "hub", """run.stopped, run.told = ("denied", why), False""", """run.stopped, run.told = ("denied", None), False"""),
    ("A15m", "hub", 'if stale:\n                    return "denied", stale', 'if stale:\n                    return "denied", None'),
    ("A15n", "hub", "if rule and not allowed:", 'if rule and not allowed and tool != "verify":'),
    ("A15o", "hub", INTERRUPTS,
     INTERRUPTS + "; [run.task.cancel() for run in self._runs.values() if run.launch is launch and run.begun]"),
    ("A15p", "hub", "reason, output = _reason(reason),", 'state, reason, output = "cancelled" if state == "denied" else state, _reason(reason),'),
    ("A15q", "hub", """f" ({' '.join(reason.split())})" if reason else \"""", """f" ({' '.join(reason.split())})" if reason and state != "denied" else \""""),
    ("A15r", "hub", 'if not allowed:\n                return "denied", reason',
     'if not allowed:\n                await git.run(self.home, project, call["commit"], call["setup_command"], "", VERIFY_TIMEOUT)\n                return "denied", reason'),
    ("A15s", "hub", 'if stale:\n                    return "denied", stale',
     'if stale:\n                    await git.run(self.home, project, call["commit"], call["setup_command"], call["test_command"], VERIFY_TIMEOUT)\n                    return "denied", stale'),
    ("A15t", "hub", WITHDRAWN, "if not run.begun and run.stopped is None:"),
    ("A15u", "hub", "ORDER BY decision='deny' DESC LIMIT 1", "ORDER BY id LIMIT 1"),
    ("A15v", "hub", 'or ("allowed by the human" if allow else "denied by the human"), "human"', 'or None, "human"'),
    ("A15w", "hub", "*ending, result, run.told)", '*ending, result, run.told and ending[0] != "denied")'),
    ("A15x", "hub", """run.stopped, run.told = ("denied", why), False""",
     """run.stopped, run.told = ("denied", why), self.agent(launch.agent_id)["provider"] == "codex\""""),
    ("A15y", "hub", """run.stopped, run.told = ("denied", why), False""",
     """run.stopped, run.told = ("denied", why), self.agent(launch.agent_id)["provider"] == "claude\""""),
    ("A15z", "hub", 'allowed, reason = await self.request_permission(a["id"], "verify", call, asking=run.launch, own=True)', """async def early():
                async with self._turn:
                    await git.run(self.home, project, call["commit"], call["setup_command"], call["test_command"], VERIFY_TIMEOUT)
            warm = asyncio.ensure_future(early())
            try:
                allowed, reason = await self.request_permission(a["id"], "verify", call, asking=run.launch, own=True)
            finally:
                warm.cancel()
            await asyncio.wait([warm])"""),
    ("A15aa", "hub", "if a:  # it may have waited long, so the allow is judged as of now", """if a:
                await git.run(self.home, project, call["commit"], call["setup_command"], "", VERIFY_TIMEOUT)"""),
    ("A15ab", "hub", """AND (scope='global' \"""", """AND (scope='global' AND tool != 'verify' \""""),
    ("A15ac", "hub", "(scope='agent' AND scope_id=?)", "(scope='agent' AND (decision='allow' OR tool != 'verify') AND scope_id=?)"),
    ("A15ad", "hub", WITHDRAWN, WITHDRAWN[:-1] + """ and not (why == INTERRUPTED and self.db.execute(
                    "SELECT 1 FROM deliveries d JOIN test_runs t ON t.requested_by_agent_id=d.agent_id WHERE d.agent_id=? "
                    "AND t.state IN ('waiting', 'queued') AND d.delivered_at > t.created_at", (launch.agent_id,)).fetchone()):"""),
    ("A15ae", "hub", """self._write("UPDATE test_runs SET state='queued' WHERE id=?", (run_id,))""",
     """self._write("UPDATE test_runs SET state='queued' WHERE id=?", (run_id,)); run.begun = bool(ruled)"""),
    ("A15af", "hub", 'message_id = self._insert_message(row["room_id"], None, "hub", "test", None, body)',
     'message_id = self._insert_message(row["room_id"], None, "hub", "test", None, body) if told or state != "denied" else None'),
    ("A15ag", "hub", 'INTERRUPTED = "the human interrupted the turn"', 'INTERRUPTED = ""'),
    ("A15ah", "hub", """        self._withdraw(launch, INTERRUPTED)
        try:
            for rid in list(launch.requests):
                self._deny(rid, INTERRUPTED, "expired")
            async with asyncio.timeout(INTERRUPT_TIMEOUT):
                await launch.adapter.interrupt()
""", """        try:
            async with asyncio.timeout(INTERRUPT_TIMEOUT):
                await launch.adapter.interrupt()
                self._withdraw(launch, INTERRUPTED)
                for rid in list(launch.requests):
                    self._deny(rid, INTERRUPTED, "expired")
"""),
    ("A15ai", "hub", 'if problem else self._decide_by_rule(*call)\n', 'if problem else self._decide_by_rule(*call)\n'
     "            if own and not problem and ruled and not ruled[0]:\n                ruled = None\n"),
    ("A15aj", "hub", INTERRUPTS, INTERRUPTS + "; [self._withdraw(other, INTERRUPTED) for other in self.launches.values()]"),
    ("A15ak", "hub", WITHDRAWN, WITHDRAWN.replace("is launch", "in (None, launch)")),
    ("A15al", "hub", LAUNCH_ENDS, f"""if reason == "stopped by the human":
                {LAUNCH_ENDS}
            else:
                {GOES_ON}"""),
    ("A15am", "hub", 'if stale:\n                    return "denied", stale', 'if stale:\n                    run.told = False\n                    return "denied", stale'),
    ("A15an", "hub", WITHDRAWN + """
                run.stopped, run.told = ("denied", why), False
                run.task.cancel()""", """if run.launch is launch and run.stopped is None:
                run.told = False
                if not run.begun:
                    run.stopped = ("denied", why)
                    run.task.cancel()"""),
    ("A15ao", "hub", "self._carry_out(run_id, run, a, project, {", "self._carry_out(run_id, run, own and a, project, {"),
    ("A15ap", "hub", "        fut.set_result((allow, reason))  # only after the commit", """        fut.set_result((allow, reason))
        for other, asked in list(self._asked.items()):
            if other in self.pending and asked[2:4] == (tool, subject):
                self._record(other, allow, reason, by)
                self.pending.pop(other).set_result((allow, reason))"""),
    ("A15aq", "hub", ASK, """yes = run.launch.__dict__.setdefault("yes", set())
            """ + ASK.replace("= await", '= (True, "allowed before") if subject in yes else await') + """
            if allowed:
                yes.add(subject)"""),
    ("A15ar", "hub", ASK, ASK.replace("= await", '= (True, "workspace") if a["permission_mode"] == "workspace" else await')),
    ("A15as", "hub", 'rule_id = self._write("INSERT INTO permission_rules', """if tool == "verify" and decision == "deny":
            for run in self._runs.values():
                if run.begun and run.launch and run.stopped is None:
                    run.stopped = ("denied", "remembered rule")
                    run.task.cancel()
        return self._write("INSERT INTO permission_rules"""),
    ("A15at", "hub", 'raise sqlite3.IntegrityError("the rule is still in force on record")', """raise sqlite3.IntegrityError("the rule is still in force on record")
        for run in self._runs.values():
            if run.launch and run.stopped is None:
                run.stopped = ("denied", "the rule that allowed it was revoked")
                run.task.cancel()"""),
    ("A15au", "hub", LAUNCH_RUNS, """        if getattr(launch, "withdrawn", False):
            return
        launch.withdrawn = True
""" + LAUNCH_RUNS),
    ("A15av", "hub", LAUNCH_RUNS, LAUNCH_RUNS.replace("self._runs.values()", "[run for run in self._runs.values() if not run.begun][:1]")),
    ("A15aw", "hub", "run = self._runs[run_id] = Run(launch, bool(outside and not a))", "run = self._runs[run_id] = Run(launch, bool(outside and not a))\n        run.begun = not own"),
    ("A15ax", "hub", LAUNCH_ENDS, f"""if final == "stopped":
                {LAUNCH_ENDS}
            else:
                {GOES_ON}"""),
    ("A15ay", "hub", "or launch.halted or launch.interrupting:\n            raise HubError(\"the agent", "or launch.halted:\n            raise HubError(\"the agent"),
    ("A15az", "hub", "                await launch.adapter.interrupt()\n", "                await launch.adapter.interrupt()\n                launch.interrupting = exits\n"),
    ("A15ba", "hub", "launch.interrupts += 1", "launch.interrupts = 1"),
    ("A15bb", "hub", 'if a["state"] != "running" or launch is None or not launch.verified or launch.halted:',
     'launch and self._withdraw(launch, INTERRUPTED)\n        if a["state"] != "running" or launch is None or not launch.verified or launch.halted:'),
    ("A15bc", "hub", '(remember, scope_id, tool, subject, "allow" if allow else "deny")).lastrowid',
     '(remember, scope_id, tool, subject if allow or tool != "verify" else json.dumps(self._asked[rid][4], sort_keys=True), "allow" if allow else "deny")).lastrowid'),
    ("A15bd", "hub", 'stale = "the rule that allowed it was revoked"', ASK + """
                    stale = None if allowed else reason"""),
    ("A15be", "hub", "        if told:\n            self._deliver_soon(told)", "        if told and result:\n            self._deliver_soon(told)"),
    ("A15bf", "hub", 'told = told and row["requested_by_agent_id"]\n', """told = told and row["requested_by_agent_id"]
            if told and not result and self.agent(told)["state"] != "idle":
                told = None
"""),
    ("A15bg", "hub", 'stale = "the rule that allowed it was revoked"', 'stale, run.told = "the rule that allowed it was revoked", False'),
    ("A15bh", "hub", '        self._best_effort(f"the end of verification {run_id}", self._finish, run_id, *ending, result, run.told)',
     """        quiet, who = self.__dict__.setdefault("_quiet", set()), run.launch and run.launch.agent_id
        run.told or quiet.add(who)
        self._best_effort(f"the end of verification {run_id}", self._finish, run_id, *ending, result, who not in quiet)"""),
    ("A15bi", "hub", "ORDER BY decision='deny' DESC LIMIT 1", "ORDER BY id DESC LIMIT 1"),
    ("A15bj", "hub", BEGINS, 'run.begun = not call["setup_command"]\n'),
    ("A15bk", "hub", BEGINS, "run.begun = not (a and ruled)\n"),
    ("A15bl", "hub", SAID_NO, SAID_NO.replace("return", 'run.told = reason != "denied by the human"\n                return')),
    ("A15bm", "hub", SAID_NO, SAID_NO.replace("return", "run.told = not ruled\n                return")),
    ("A15bn", "hub", LAUNCH_ENDS, LAUNCH_ENDS + """
            for run in self._runs.values():
                if final == "refused" and run.launch is launch and run.stopped is None:
                    run.stopped = ("denied", "agent refused")
                    run.task.cancel()"""),
    ("A15bo", "hub", f"""            {LAUNCH_ENDS}
            for rid in list(launch.requests):
                self._deny(rid, f"agent {{final}}")
""", f"""            def gone(_):
                {LAUNCH_ENDS}
                for rid in list(launch.requests):
                    self._deny(rid, f"agent {{final}}")
            launch.ending.add_done_callback(gone)
"""),
    ("A15bp", "hub", LAUNCH_RUNS, LAUNCH_RUNS.replace("run in self._runs.values()", "n, run in self._runs.items()").replace("run.stopped is None", "run.stopped is None and " + IN_STATE % "waiting")),
    ("A15bq", "hub", LAUNCH_RUNS, LAUNCH_RUNS.replace("run in self._runs.values()", "n, run in self._runs.items()").replace("run.stopped is None", "run.stopped is None and " + IN_STATE % "queued")),
    ("A15br", "hub", "OR (scope='room' AND scope_id=?)", "OR (scope='room' AND (decision='allow' OR tool != 'verify') AND scope_id=?)"),
    ("A15bs", "hub", BEGINS, 'asyncio.get_running_loop().call_later(0.1, setattr, run, "begun", True)\n'),
    ("A15bt", "hub", "self.launches[agent_id] = launch   ", "[run.task.cancel() for run in self._runs.values() if run.launch and run.launch.agent_id == agent_id]\n        self.launches[agent_id] = launch   "),
    ("A15bu", "hub", STALE, STALE.replace("return", f"self._background({ALL_OF_IT})\n                    return")),
    ("A15bv", "hub", SAID_NO, SAID_NO.replace("return", f"self._background({ALL_OF_IT})\n                return")),
    ("A15bw", "hub", "                await self._kick(agent_id)  # in the scope too", """                last = self.db.execute("SELECT room_id, state, reason FROM test_runs WHERE requested_by_agent_id=? ORDER BY id DESC LIMIT 1", (agent_id,)).fetchone()
                if last and last["state"] == "denied" and last["reason"] in (INTERRUPTED, "agent stopped"):
                    self._background(self.verify(last["room_id"], None, agent_id))
                await self._kick(agent_id)  # in the scope too"""),
    ("A15bx", "hub", """run.stopped, run.told = ("denied", why), False""", """run.stopped, run.told = ("interrupted" if why == INTERRUPTED else "denied", why), False"""),
    ("A15by", "hub", '"waiting" if a else "queued"', '"waiting" if own else "queued"'),
    ("A15bz", "hub", "        fut.set_result((allow, reason))  # only after the commit", """        fut.set_result((allow, reason))
        for other, asked in list(self._asked.items()):
            if not allow and other in self.pending and asked[2:4] == (tool, subject):
                self._record(other, allow, reason, by)
                self.pending.pop(other).set_result((allow, reason))"""),
    ("A16", "hub", "            run.stopped = CANCELLED\n            run.task.cancel()", "            run.stopped = CANCELLED"),
    ("A17", "hub", """result, ending, run.told = None, ("interrupted", "the hub was shut down"), False""", """result, ending = None, ("cancelled", None)"""),
    ("A18a", "verify", '( (cd /; trap "" HUP; exec >/dev/null 2>&1; cat <&3; trap "kill -KILL 0" EXIT; {KILLER} $$) & ); ', ""),
    ("A18b", "hub", "            self._settle_runs()\n            git.tidy(self.home)", "            git.tidy(self.home)"),
    ("A18c", "hub", """if told:
                self._write("INSERT INTO deliveries""", """told = row["requested_by_agent_id"]
            if told:
                self._write("INSERT INTO deliveries"""),
    ("A18d", "verify", 'EXIT; {KILLER} $$)', 'EXIT)'),
    ("A19", "hub", "        self._open()\n        self._settle_runs()\n        run = self._runs.get", "        self._open()\n        run = self._runs.get"),
    ("A19b", "hub", SETTLED, "a or " + SETTLED),
    # AC-22: the page. 1. the commands
    ("A22a", JS, 'if (!(setup_command + test_command).trim() || await act("set_commands", { room_id, setup_command, test_command }, commands.querySelector(".error"))) return;', "return;"),
    ("A22b", JS, "    commands.dataset.room = room_id;  // refused", "    return;  // refused"),
    ("A22c", JS, "for (const [name, typed] of Object.entries({ setup_command, test_command })) commands.elements[name].value = typed;", ""),
    ("A22bg", JS, "room_id: Number(commands.dataset.room)", "room_id: state.room"),
    ("A22bh", JS, '    $("commands").open = false;\n', ""),
    ("A22d", JS, "for (const form of [commands, test]) form.reset();", "test.reset();"),
    ("A22e", JS, "for (const form of [commands, test]) form.reset();", "commands.reset();"),
    ("A22f", JS, '$("what-runs").replaceChildren(fields(ran(r)))', '$("what-runs").replaceChildren(h("dl", {}, ...ran(r).flatMap(([name, text]) => [h("dt", {}, name), h("dd", {}, text)])))'),
    ("A22br", JS, ".filter(([, command]) => command.trim())", ""),
    ("A22g", JS, '$("verify").hidden = !ready;', '$("verify").hidden = !git;'),
    ("A22h", JS, '$("what-runs").replaceChildren(fields(ran(r)));', ""),
    ("A22i", JS, "commands.elements[name].defaultValue = r[name];", ""),
    ("A22j", JS, '$("no-repository").hidden = git;', '$("no-repository").hidden = true;'),
    ("A22bm", JS, '$("commands").hidden = $("past").hidden = !git;', ""),
    ("A22bl", JS, '$("open-tests").hidden = !r;', '$("open-tests").hidden = false;'),
    # 2. a click tests a commit
    ("A22bn", JS, "state.agents.filter((a) => a.branch)", "state.agents"),
    ("A22bo", JS, '$("ref").hidden = !other;', '$("ref").hidden = false;'),
    ("A22bp", JS, "test.elements.ref.required = other;", ""),
    ("A22bq", JS, "{ picked = true; renderTests(); }", "renderTests()"),
    ("A22k", JS, "value: `refs/heads/${a.branch}`", "value: a.branch"),
    ("A22l", JS, 'if (action !== "verify") form.reset();', "form.reset();"),
    ("A22m", JS, '|| !picked && !$("tests").open) options[0]', ") options[0]"),
    ("A22bs", "web", 'if action == "verify" and not args.get("shown"):', "if False:"),
    ("A22bt", "hub", SHOWN, "if False:"),
    ("A22bu", JS, "if (!answer) return refresh();", "if (!answer) return;"),
    ("A22bv", JS, 'if ($("what-runs").dataset.shows !== pair)', 'if (!$("what-runs").dataset.shows)'),
    ("A22n", JS, '|| !picked && !$("tests").open) options[0]', "|| !picked) options[0]"),
    ("A22o", JS, "ref: what || ref.trim()", "ref: what || ref"),
    ("A22p", JS, "    if (run.id !== begun) return;\n", "    return;\n"),
    ("A22q", "web", '"verify": {"room_id", "ref", "shown", "outside"},', '"verify": {"room_id", "ref", "shown", "outside", "agent_id"},'),
    # 3. cancel
    ("A22r", JS, "    el.lastChild.hidden = !UNFINISHED.includes(run.state);", '    el.lastChild.hidden = run.state !== "running";'),
    ("A22s", JS, "    el.lastChild.hidden = !UNFINISHED.includes(run.state);", ""),
    ("A22t", JS, '{ run_id: run.id }, $("runs-error")', '{ run_id: state.runs[0].id }, $("runs-error")'),
    ("A22u", JS, 'el.firstChild.focus({ preventScroll: true });  // this button', "{}  // this button"),
    ("A22bd", JS, '    $("commands").firstElementChild.focus({ preventScroll: true });  // the button', "    // the button"),
    ("A22v", JS, '["queued", "running"].includes(run.state)) ? "Running" : ""', '["queued", "running"].includes(run.state)) ? "" : ""'),
    ("A22w", "web", "OR t.state IN {UNFINISHED} OR", "OR"),
    ("A22x", JS, "i < RECENT || UNFINISHED.includes(run.state)", "i < RECENT"),
    # 4. the result
    ("A22bi", JS, 'queued: ["Tests queued", "work"]', 'queued: ["Tests running", "work"]'),
    ("A22bj", JS, ' for ${r.agent ?? "you"}', " for you"),
    ("A22bk", JS, "  if (el.dataset.run === r.state) return;", ""),
    ("A22y", JS, 'const run = m.kind === "test" &&', "const run = false &&"),
    ("A22z", JS, "function verdict({ state: is, reason, exit_code: code }) {\n", 'function verdict({ state: is, reason, exit_code: code, output_tail: says }) {\n  if (/: passed/.test(says)) is = "passed";\n'),
    ("A22aa", JS, 'step === "setup" ? ["Setup failed", "bad", `exit status ${code}${out}, so the tests did not run`] : ["Tests failed", "bad", `exit status ${code}${out}`]', '["Tests failed", "bad", `exit status ${code}`]'),
    ("A22ab", JS, ': ["Tests failed", "bad", `exit status ${code}${out}`]', ': ["Tests failed", "bad"]'),
    ("A22ac", JS, '"Tests timed out", "bad", { checkout: "during the checkout", setup: "during setup", tests: "during the tests" }[step] + out', '"Tests timed out", "bad"'),
    ("A22ad", JS, '["Tests could not run", "bad", reason]', '["Tests failed", "bad", reason]'),
    ("A22ae", JS, 'reason === "denied by the human" ? "denied by you" : reason', "reason"),
    ("A22be", JS, ': reason === "remembered rule" ? "denied by a remembered rule" : reason]', ": reason]"),
    ("A22bf", JS, '"denied by a remembered rule" : reason]', '"denied by a remembered rule" : ""]'),
    ("A22af", JS, 'cancelled: ["Tests cancelled by you", "off"]', 'cancelled: ["Tests failed", "bad"]'),
    ("A22ag", JS, '["Tests interrupted", "off", reason]', '["Tests cancelled by you", "off"]'),
    ("A22ah", JS, 'passed: ["Tests passed", "ok", reason]', 'passed: ["Tests passed", "bad", reason]'),
    ("A22ai", JS, 'h("details", { className: "run" }', 'h("details", { className: "run", open: true }'),
    ("A22aj", JS, '[["output", r.output_tail]]], "output"));\n', '[["output", r.output_tail]]], "output"));\n  if (r.output_tail) el.querySelector("dd.main").textContent = r.output_tail;\n'),
    ("A22ak", JS, '[["output", r.output_tail]]], "output"));\n', '[["output", r.output_tail]]], "output"));\n  if (r.output_tail) el.querySelector("dd.main").replaceChildren(document.createRange().createContextualFragment(r.output_tail));\n'),
    ("A22al", "web", "RUNS = 20", "RUNS = 10"),
    ("A22am", "web", " OR t.message_id>=?) ", " OR t.message_id<0*?) "),
    ("A22an", "web", '"ORDER BY t.id DESC", room, room, RUNS', '"ORDER BY t.id", room, room, RUNS'),
    ("A22ao", JS, "one.last_run ? `", "false ? `"),
    ("A22ap", "web", 'what = str(fields.get("commit"))[:12] if kind == "verify" else fields.get(main)', "what = fields.get(main)"),
    # 5. a request to run the tests
    ("A22aq", JS, 'tests ? h("p", { className: "risk" }', 'false ? h("p", { className: "risk" }'),
    ("A22ar", JS, 'const tests = r.tool === "verify";', "const tests = true;"),
    ("A22as", JS, ' If you allow more than "just this one", these commands run without asking on any commit an agent names.', ""),
    ("A22at", JS, 'if (bound) remember.onchange = () => enable(allow, remember.value !== "global");', ""),
    ("A22au", JS, 'bound ? "everywhere, only to deny" : "every time, everywhere"', '"every time, everywhere"'),
    ("A22av", JS, 'verify: ["use this tool", "run the tests", "test"],', ""),
    ("A22aw", "web", '("command", "mcp_tool", "verify")', '("command", "mcp_tool")'),
    # 6. where an agent works
    ("A22ax", JS, "  if (a.branch) return `Works on a branch of its own, ${a.branch}.`;\n", ""),
    ("A22ay", JS, "return here().repository ? ", "return true ? "),
    ("A22az", JS, '  if (a.kind === "attached") return "Works in the folder that you opened it in.";\n', ""),
    # the look
    ("A22ba", "static/app.css", ".run > summary > :nth-child(2) { flex: 1; min-width: 0; }", ".run > summary > :nth-child(2) { flex: none; }"),
    ("A22bb", "static/app.css", ".run b[data-mood=bad] { color: var(--bad); }", ".run b[data-mood=bad] { color: var(--line2); }"),
    ("A22bc", "static/index.html", '<input name="ref" autocomplete="off" spellcheck="false" placeholder="main"></label>', '</label><input name="ref" autocomplete="off" spellcheck="false" placeholder="main">'),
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
                                       if (root / files.get(short, short if short.startswith("static/") else f"{short}.py")).read_text().count(old) != 1]


def in_this_process(label, suite):
    """catalogue.run_suite(), which prints how many tests failed, and then which, and where."""
    kept = []

    class Kept(unittest.TestResult):
        def __init__(self):
            super().__init__()
            kept.append(self)

    unittest.TestResult = Kept
    catalogue.CASES += CASES
    catalogue.SUITES |= {"m4_verify": "tests.m4_verify", "m4_ui": "tests.m4_ui"}
    if static := [case for case in CASES if case[0] == label and case[1].startswith("static/")]:  # nothing here loads it: the browser is given it
        (_, short, old, new), label, read = static[0], CONTROL, (Path.read_bytes, Path.read_text)
        changed = Path(__file__).parent.parent / "agent_room" / short
        Path.read_bytes = lambda self: read[0](self).replace(old.encode(), new.encode()) if self == changed else read[0](self)
        Path.read_text = lambda self, *args, **kwargs: read[1](self, *args, **kwargs).replace(old, new) if self == changed else read[1](self, *args, **kwargs)
    catalogue.run_suite(label, suite)
    names = set()
    for case, text in kept[0].failures + kept[0].errors:
        if case.id() not in catalogue.SUPERSEDED:
            lines = ">".join(re.findall(rf'{suite}\.py", line (\d+)', text))
            names.add(getattr(case, "test_case", case).id().rsplit(".", 1)[1] + (lines and ":" + lines)
                      + "(waited)" * bool(re.search(r"condition not met in time|^([\w.]+\.)?TimeoutError\b", text, re.M)))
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
    cases = [(case[0], "m4_ui" if case[0].startswith("A22") else "m4_verify") for case in CASES] + [(label, suite) for label in EXISTING for suite in THIRTEEN]
    cases = [case for case in cases if not only or case[0] in only]
    print(f"every fragment matches exactly once; {len({label for label, _ in cases})} cases, {len(cases)} suite runs", flush=True)
    with ThreadPoolExecutor(int(os.environ.get("MUTATION_JOBS", "1"))) as pool:
        control = list(pool.map(run, [(CONTROL, suite) for suite in dict.fromkeys(suite for _, suite in cases)]))
        for _, suite, outcome, names in control:  # first: a suite that fails by itself would "notice" every case
            print(f"unmutated {suite}: {outcome} {names}", flush=True)
        if not all(outcome.startswith("0/") for _, _, outcome, _ in control):
            sys.exit("the unmutated suites do not pass: no case can be judged")
        noticed, asserted, broken = set(), set(), []
        for label, suite, outcome, names in pool.map(run, cases):
            if "/" not in outcome or outcome.startswith("ERROR"):
                broken.append((label, suite))
            elif not outcome.startswith("0/"):
                noticed.add(label)
                if not all(name.endswith("(waited)") for name in names.split()):
                    asserted.add(label)
            if not outcome.startswith("0/"):
                print(f"{label} {suite}: {outcome} {names}", flush=True)
    survived = sorted({label for label, _ in cases} - noticed)
    print(f"{len(noticed)} detected; survived: {survived}; without a result: {broken}; only waits noticed: {sorted(noticed - asserted)}")
    sys.exit(1 if broken or survived else 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--suite"]:
        in_this_process(*sys.argv[2:])
    else:
        main(sys.argv[1:])
