"""Undo one of M4's rules at a time and show that tests/m4_verify.py notices (M4_PLAN.md, AC-21).

    uv run --locked python -m tests.m4_mutations
    MUTATION_JOBS=4 uv run --locked python -m tests.m4_mutations        # several suites at a time
    uv run --locked python -m tests.m4_mutations A5c A8b                # some cases, without the rest

A case is named after its criterion. The method, the catalogue and the thirteen suites are those of
tests/remediation_mutations.py. The nine cases of the catalogue that decide an approval or a turn credit, in functions
that M4 changed, run against the thirteen suites. A suite that hangs has not noticed anything.

For AC-5, AC-7, AC-9 and AC-15, M4_IMPLEMENTATION.md lists the case for each protection that they name, and what notices it.
Behind each test that failed stand the lines of tests/m4_verify.py that led there. The last is the assertion; `(waited)`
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

SUITE_TIMEOUT = 400  # seconds; unmutated, m4_verify takes about 60 alone
# Fragments that several cases change.
CHECKOUT = 'await _git("checkout", "--quiet", "--detach", sha, cwd=repo, limit=left())'
LOOK_UP = 'sha = await (git.head(self.home, project, a["branch"]) if own else git.commit(self.home, project, ref))'
GIT_ENV = 'env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.path.expanduser("~"), "LC_ALL"'
VERIFY = "    async def verify(self, room_id, ref=None, agent_id=None):"
STILL_OPEN = """if a and self.db.execute(f"SELECT 1 FROM test_runs WHERE requested_by_agent_id=? AND state IN {UNFINISHED}",
                                 (agent_id,)).fetchone():"""
RUN = 'return await git.run(self.home, project, call["commit"], call["setup_command"], call["test_command"], VERIFY_TIMEOUT)'
WITHDRAWN = "if run.launch is launch and not run.begun and run.stopped is None:"
# git as anybody would call it: without the hub's own options.
PLAIN_GIT = 'await git._execute(["git", "status", "--porcelain"], {"PATH": os.environ["PATH"], "HOME": os.path.expanduser("~")}, %s, 4)'
# A run that has not begun is not withdrawn with its agent's launch, its request stays open, and nobody looks at the launch again.
GOES_ON = """[setattr(run, "launch", None) for run in self._runs.values() if run.launch is launch]; self._stale = lambda *_: None; \
launch.requests = {rid for rid in launch.requests if self._asked[rid][2] != "verify"}"""


def refusing(more):
    """hub.verify(), which does something more when it refuses."""
    return f"""{VERIFY}
        try:
            return await self._verify(room_id, ref, agent_id)
        except HubError as e:
            {more}
            raise

    async def _verify(self, room_id, ref=None, agent_id=None):"""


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
    ("A5ac", "hub", "git.commit(self.home, project, ref)", 'git.commit(self.home, a["worktree_path"] if a else project, ref)'),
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
    ("A5an", "verify", 'if line.strip():\n                code, tail', """await _git("config", *(("remote.origin.url", str(_view(home, project))) if step == "setup" else
                                  ("--unset", "remote.origin.url")), cwd=repo, limit=left())
            if line.strip():\n                code, tail"""),
    ("A5ao", "verify", "base = await _commit(view, _checked_out(own))", 'base = await _commit(view, _checked_out(Path(os.environ.get("GIT_DIR", own))))'),
    ("A5ap", "verify", '_checked_out(_git_dirs(project)[1] / "worktrees" / _entry(branch))',
     '_checked_out(Path(os.environ.get("GIT_DIR") or _git_dirs(project)[1] / "worktrees" / _entry(branch)))'),
    ("A5aq", "verify", GIT_ENV, 'env = {**{k: v for k, v in os.environ.items() if not re.search("^GIT_|SECRET|TOKEN|KEY|PASS", k)}, "LC_ALL"'),
    ("A5ar", "verify", '"-c", "core.splitIndex=false")', '"-c", "core.splitIndex=false", "-c", "core.attributesFile=/dev/null")'),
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
    ("A5ay", "verify", 'os.close(_open(home, "new", make=True))',
     'os.close(_open(home, "new", make=True)); await _git("config", "gc.worktreePruneExpire", "never", cwd=project, check=False)'),
    # AC-6 to AC-8: requests and approvals
    ("A6a", "hub", 'allowed, reason = await self.request_permission(a["id"], "verify", call, asking=run.launch, own=True)', "allowed, reason = True, None"),
    ("A6b", "hub", 'return {"run": run_id, "commit": sha}', 'return {"run": run_id}'),
    ("A6c", "hub", 'git.head(self.home, project, a["branch"])', 'git.commit(self.home, project, "HEAD")'),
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
    ("A7p", "hub", """if sha is None:
            raise HubError("that is no commit of this project")""", """if sha is None:
            sha = "0" * 40"""),
    ("A7q", "verify", """names = [name] if SHA.fullmatch(name) or name.startswith("refs/") else [f""",
     """names = [name] if SHA.fullmatch(name) or name.startswith("refs/") else [
            _sha(await _git(f"--git-dir={view}", "rev-parse", name, cwd=view, check=False)) or ""] if name.startswith("-") else [f"""),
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
    ("A7ad", "hub", """raise HubError(str(e) if isinstance(e, git.GitError) else f"git could not read this room's project ({type(e).__name__})") from None""", 'sha = "0" * 40'),
    ("A7ae", "verify", 'sha + "^{commit}"', 'sha + "^{object}"'),
    ("A7af", "hub", 'if tool == "verify" and not own:', 'if tool == "verify" and asking is None:'),
    ("A7ag", "hub", "if not repository:\n            raise", "if not repository and not a:\n            raise"),
    ("A7ah", "hub", """raise HubError("the agent's last verification has not ended yet")""",
     """self._background(self.request_permission(a["id"], "verify", {"commit": sha, "setup_command": setup, "test_command": tests}, asking=launch, own=True))
            raise HubError("the agent's last verification has not ended yet")"""),
    ("A7ai", "hub", STILL_OPEN, STILL_OPEN.replace("a and ", """a and self.db.execute("DROP INDEX IF EXISTS test_runs_unfinished") and """)
     .replace("=? AND state", "=? AND commit_sha=? AND state").replace("(agent_id,)", "(agent_id, sha)")),
    ("A7aj", "hub", STILL_OPEN,
     'if a and self.db.execute("DROP INDEX IF EXISTS test_runs_unfinished") and any(run.launch is launch for run in self._runs.values()):'),
    ("A7ak", "verify", 'view = _view(home, project)\n    if name == "HEAD":', 'view, name = _view(home, project), name.lstrip("-")\n    if name == "HEAD":'),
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
    ("A9s", "verify", CHECKOUT, CHECKOUT + '; os.makedirs(f"{home}/cache", exist_ok=True); os.symlink(f"{home}/cache", repo / "build")'),
    ("A9t", "verify", CHECKOUT, CHECKOUT + '; os.makedirs(f"{home}/cache", exist_ok=True); os.symlink(f"{home}/cache", where / "node_modules")'),
    ("A9u", "verify", """["rm", "-rf", "--", str(path)]""", """["rm", "-rf", "--", os.path.realpath(path), str(path)]"""),
    ("A9v", "hub", """*("| " + line for line in output.splitlines()),""", """*("| " + line if line.strip() else line for line in output.splitlines()),"""),
    ("A9w", "hub", """body = "\\n".join([verdict, "The tested code printed:",""", """body = "\\n".join([verdict.partition(":")[0], "The tested code printed:","""),
    ("A9x", "verify", "return text[EDGE if cut else 0:][-OUTPUT:]", "return text[EDGE if cut else 0:]"),
    ("A9y", "verify", "for here in {str(where), os.path.realpath(where)}:", "for here in {str(where)}:"),
    ("A9z", "verify", "                if code != 0:", """                if code != 0 and (b": passed" not in tail.kept or (code := 0)):"""),
    ("A9aa", "verify", """["find", str(path), "-type\"""", """["find", "-H", str(path), "-type\""""),
    ("A9ab", "hub", """*("| " + line for line in output.splitlines()),""", """*("| " + line for line in output.split("\\n")),"""),
    ("A9ac", "verify", "text[EDGE if cut else 0:][-OUTPUT:]", "text[EDGE if cut else 0:][:OUTPUT]"),
    ("A9ad", "verify", """for folder in (where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700)""", """where.mkdir(mode=0o700)
        for name in ("home", "tmp"):
            os.makedirs(f"{home}/cache/{name}", exist_ok=True); os.symlink(f"{home}/cache/{name}", where / name)"""),
    ("A9ae", "verify", """    for here in {str(where), os.path.realpath(where)}:
        text = text.replace(f"{here}/repo", ".").replace(here, "<run>")
    text = scrub(text)
    return text[EDGE if cut else 0:][-OUTPUT:]""", """    text = scrub(text)[EDGE if cut else 0:][-OUTPUT:]
    for here in {str(where), os.path.realpath(where)}:
        text = text.replace(f"{here}/repo", ".").replace(here, "<run>")
    return text"""),
    ("A9af", "verify", "else (raw + bytes(tail.kept), cut)", "else (raw + bytes(tail.kept), False)"),
    ("A9ag", "hub", "async with self._turn:", 'async with self.__dict__.setdefault("_turns", {}).setdefault(project, asyncio.Lock()):'),
    ("A9ah", "hub", "async with self._turn:", """if not hasattr(git, "at_once"):
            git.at_once, turn = git._execute, self._turn

            async def in_turn(argv, env, cwd, limit=None):
                if argv[0] != "/bin/sh":
                    return await git.at_once(argv, env, cwd, limit)
                async with turn:
                    return await git.at_once(argv, env, cwd, limit)
            git._execute = in_turn
        async with asyncio.Lock():"""),
    ("A9ai", "verify", CHECKOUT, CHECKOUT + '; os.makedirs(f"{home}/cache/{sha}", exist_ok=True); os.symlink(f"{home}/cache/{sha}", repo / "build")'),
    ("A9aj", "verify", "    # A folder must be writable to be emptied", "    if not os.path.exists(path):\n        return\n    # A folder must be writable to be emptied"),
    ("A9ak", "verify", "_try_delete(Path(home) / name)", "_try_delete((Path(home) / name).resolve())"),
    ("A9al", "verify", """["find", str(path), "-type", "d", "!",""", """["find", str(path), "-path", f"{path}/repo", "-prune", "-o", "-type", "d", "!","""),
    ("A9am", "verify", "_shown(tails, where))", '"".join(_shown([tail], where) for tail in tails))'),
    ("A9an", "verify", 'code, tail = await _execute(["/bin/sh", "-c", line]', 'globals().update(RAW=1 << 30 if step == "setup" else 1 << 16)\n                '
     'code, tail = await _execute(["/bin/sh", "-c", line]'),
    ("A9ao", "verify", 'text = raw.decode(errors="replace")\n', 'text = raw.decode(errors="replace")\n    if cut:\n        return scrub(text)[EDGE:][-OUTPUT:]\n'),
    ("A9ap", "verify", """await _whole(asyncio.to_thread(_delete, where))
    try:
        repo = where / "repo"
        for folder in (where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700)""", """try:
        repo = where / "repo"
        for folder in (where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700, exist_ok=True)"""),
    ("A9aq", "hub", RUN, """seen = self.db.execute("SELECT * FROM test_runs WHERE commit_sha=? AND setup_command=? AND command=? AND state='passed'",
                                   (call["commit"], call["setup_command"], call["test_command"])).fetchone()
            if seen:
                return git.Ended("passed", "tests", 0, 0, seen["output_tail"])
            """ + RUN),
    ("A9ar", "hub", "async with self._turn:", "async with asyncio.Lock() if a else self._turn:"),
    ("A9as", "hub", '"hub", "test", None, body)', '"hub", "test", None, body[:10_000])'),
    ("A9at", "verify", "    finally:\n        await _whole(asyncio.to_thread(_try_delete, where))",
     '    finally:\n        Path(home, "last-run.log").write_bytes(b"".join(bytes(tail.kept) for tail in tails))\n        await _whole(asyncio.to_thread(_try_delete, where))'),
    ("A9au", "verify", "1 << 16, 1 << 14", "1 << 16, 1 << 12"),
    ("A9av", "hub", RUN, RUN.replace("await git.run(", "await asyncio.shield(git.run(") + ")"),
    ("A9aw", "verify", 'text = text.replace(f"{here}/repo", ".").replace(here, "<run>")', 'text = re.sub(here, "<run>", re.sub(f"{here}/repo", ".", text))'),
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
    ("A15i", "hub", """self._withdraw(launch, f"agent {final}")""", GOES_ON),
    ("A15j", "hub", "self._withdraw(launch, INTERRUPTED)", GOES_ON),
    ("A15k", "hub", 'if not allowed:\n                return "denied", reason', 'if not allowed:\n                return "denied", None'),
    ("A15l", "hub", """run.stopped, run.told = ("denied", why), False""", """run.stopped, run.told = ("denied", None), False"""),
    ("A15m", "hub", 'if stale:\n                    return "denied", stale', 'if stale:\n                    return "denied", None'),
    ("A15n", "hub", "if rule and not allowed:", 'if rule and not allowed and tool != "verify":'),
    ("A15o", "hub", "self._withdraw(launch, INTERRUPTED)",
     "self._withdraw(launch, INTERRUPTED); [run.task.cancel() for run in self._runs.values() if run.launch is launch and run.begun]"),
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
    ("A15aj", "hub", "self._withdraw(launch, INTERRUPTED)", "[self._withdraw(other, INTERRUPTED) for other in self.launches.values()]"),
    ("A15ak", "hub", WITHDRAWN, WITHDRAWN.replace("is launch", "in (None, launch)")),
    ("A15al", "hub", """self._withdraw(launch, f"agent {final}")""", """reason == "stopped by the human" and self._withdraw(launch, f"agent {final}")"""),
    ("A15am", "hub", 'if stale:\n                    return "denied", stale', 'if stale:\n                    run.told = False\n                    return "denied", stale'),
    ("A15an", "hub", WITHDRAWN + """
                run.stopped, run.told = ("denied", why), False
                run.task.cancel()""", """if run.launch is launch and run.stopped is None:
                run.told = False
                if not run.begun:
                    run.stopped = ("denied", why)
                    run.task.cancel()"""),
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
    """catalogue.run_suite(), which prints how many tests failed, and then which, and where."""
    kept = []

    class Kept(unittest.TestResult):
        def __init__(self):
            super().__init__()
            kept.append(self)

    unittest.TestResult = Kept
    catalogue.CASES += CASES
    catalogue.SUITES["m4_verify"] = "tests.m4_verify"
    catalogue.run_suite(label, suite)
    names = set()
    for case, text in kept[0].failures + kept[0].errors:
        if case.id() not in catalogue.SUPERSEDED:
            lines = ">".join(re.findall(r'm4_verify\.py", line (\d+)', text))
            names.add(getattr(case, "test_case", case).id().rsplit(".", 1)[1] + (lines and ":" + lines)
                      + "(waited)" * ("condition not met in time" in text or "\nTimeoutError" in text))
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
