"""Everything that runs git or a room's commands (ARCHITECTURE §10.1, M4_PLAN.md). It knows nothing of the hub.

Agents can write to a project's git config, because every linked worktree shares it. So git, as it is run here,
writes no file under that config, may not fetch, runs no hook, and gets nothing of the hub's environment but PATH
and HOME. It is never run inside an agent's worktree either: the agent decides what `.git` says there.

Two things are deleted here and nothing else: a run's folder, and what an unfinished start made.
"""
import asyncio
import json
import logging
import os
import re
import shutil
import signal
import subprocess
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple

from .sanitize import scrub

log = logging.getLogger("agent_room")

GIT = ("git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false")
SHA = re.compile("[0-9a-f]{40}(?:[0-9a-f]{24})?")
OUTPUT = 4000          # characters of a run's output that are kept
RAW, EDGE = 1 << 16, 1 << 14  # bytes held while it runs, and how much of their beginning may be half a secret
# The command runs in a session of its own, with no stdin. A watcher beside it reads a pipe that only the hub holds
# open. When that closes, however the hub ended, the watcher kills the whole group.
WATCHED = 'exec 3<&0; (exec >/dev/null 2>&1; cat <&3; kill -KILL 0) & exec 3<&- </dev/null; exec "$@"'


class GitError(Exception):
    """Git refused, or something is in the way. Its text is for the human."""


class Ended(NamedTuple):
    """How a run's commands ended."""
    state: str             # passed | failed | timed out
    step: str              # the last one that ran: checkout | setup | tests
    exit_code: int | None  # as a shell reports it: death by signal n is 128 + n
    seconds: float
    output: str


class _Tail(asyncio.Protocol):
    """The end of what a command prints. The rest is read and dropped."""

    def __init__(self):
        self.kept, self.cut = bytearray(), False
        self.closed = asyncio.get_running_loop().create_future()

    def data_received(self, data):
        self.kept += data
        if len(self.kept) > RAW:
            self.cut = True
            del self.kept[:-RAW]

    def connection_lost(self, exc):
        self.closed.done() or self.closed.set_result(None)


async def _whole(coro):
    """Clean-up that no cancellation cuts short, not a second one either. It is raised once the clean-up is done."""
    task, cancelled = asyncio.ensure_future(coro), None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as e:
            cancelled = e
        except Exception:
            break  # raised below
    if cancelled:
        task.exception()  # looked at, so that asyncio does not report it as forgotten
        raise cancelled
    return task.result()


async def _execute(argv, env, cwd, limit=None):
    """Run one program. Returns (exit code, or None at the limit, and its _Tail). Its whole group is gone by then."""
    tail, spawning, transport = _Tail(), None, None
    stdin, held = os.pipe()  # `held` is this process's end of the watcher's pipe
    read, stdout = os.pipe()

    async def finish():
        if spawning:
            await asyncio.wait([spawning])  # a cancellation can come while it is being started
        os.close(stdin)
        os.close(stdout)
        if spawning and spawning.exception() is None:
            with suppress(ProcessLookupError):
                os.killpg(spawning.result().pid, signal.SIGKILL)  # shortcut: no grace; SIGTERM first when a real suite needs it
            await spawning.result().wait()
        if transport:
            await asyncio.wait([tail.closed], timeout=1)  # a process that left the session may hold the output open
            transport.close()
        os.close(held)

    code = None
    try:
        transport, _ = await asyncio.get_running_loop().connect_read_pipe(lambda: tail, os.fdopen(read, "rb", 0))
        spawning = asyncio.ensure_future(asyncio.create_subprocess_exec(
            "/bin/sh", "-c", WATCHED, "sh", *argv, env=env, cwd=cwd, start_new_session=True,
            stdin=stdin, stdout=stdout, stderr=asyncio.subprocess.STDOUT))
        process = await asyncio.shield(spawning)
        with suppress(TimeoutError):
            async with asyncio.timeout(limit):
                code = await process.wait()  # only for the process: the output is not asyncio's pipe
    finally:
        await _whole(finish())
    return code if code is None or code >= 0 else 128 - code, tail


async def _git(*args, cwd, limit=None, protocol="none", check=True, **env):
    """What git printed, its warnings first, or None if it failed and `check` is off."""
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.path.expanduser("~"), "LC_ALL": "C",
           "GIT_ALLOW_PROTOCOL": protocol, "GIT_TERMINAL_PROMPT": "0", **env}
    code, tail = await _execute([*GIT, *args], env, cwd, limit)
    text = tail.kept.decode(errors="replace").strip()
    if code is None:
        raise TimeoutError
    if code and check:
        raise GitError(f"git {args[0]} failed: {(text.splitlines() or ['no output'])[-1][:200]}")
    return None if code else text


# ---- commits ---------------------------------------------------------------------------------

async def commit(project, ref):
    """The full SHA a ref names in the project's repository, or None if it names no commit there."""
    if ref.startswith("-"):
        return None
    said = await _git("rev-parse", "--verify", "--quiet", ref + "^{commit}", cwd=project, check=False)
    sha = (said or "").splitlines()[-1:]
    return sha[0] if sha and SHA.fullmatch(sha[0]) else None


async def head(project, worktree):
    """The commit a worktree is on, as the project's repository has it on record."""
    for entry in (await _git("worktree", "list", "--porcelain", cwd=project)).split("\n\n"):
        said = dict(line.split(" ", 1) for line in entry.splitlines() if " " in line)
        if os.path.realpath(said.get("worktree", "")) == os.path.realpath(worktree):
            return await commit(project, said.get("HEAD", "-"))  # all zeros on a branch without a commit
    return None


# ---- an agent's worktree -----------------------------------------------------------------------

def _own_repository(home):
    """A repository of the hub's own, with its own config and no objects. It writes the files of every worktree."""
    own = Path(home) / "git"
    if not (own / "HEAD").exists():  # not awaited: two first starts must not make it at once
        subprocess.run([*GIT, "init", "--quiet", "--bare", "--template=", str(own)], check=True, timeout=30,
                       env={"PATH": os.environ.get("PATH", os.defpath), "HOME": os.path.expanduser("~")})
    return own


async def make_worktree(home, project, path, branch, record):
    """Make an agent's worktree on a new branch, from the commit the project has checked out, then call `record()`.

    Nothing that exists is reused or overwritten. What an attempt made that does not get to its end is removed.
    """
    root = Path(f"{home}-worktrees")
    base = await commit(project, "HEAD")
    if base is None:
        raise GitError("the project has no commit yet")
    if os.path.lexists(path):
        raise GitError(f"{path} already exists, and Agent Room does not reuse it: move or remove it first")
    if await _git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=project, check=False):
        raise GitError(f"the branch {branch} already exists, and Agent Room does not reuse it: rename or delete it first")
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.geteuid():
        raise GitError(f"{root} is not a directory of this user's own")
    root.chmod(0o700)
    Path(path).parent.mkdir(exist_ok=True)

    async def undo():
        await _git("worktree", "remove", "--force", "--force", path, cwd=project, check=False)
        await _git("update-ref", "-d", f"refs/heads/{branch}", base, cwd=project, check=False)  # only if it is still there

    try:
        # Only the entry: git would write the files under the config that agents share. Never cut short, or half an
        # entry would be left; there is nothing slow in it.
        await _whole(_git("worktree", "add", "--quiet", "--no-checkout", "-b", branch, path, base, cwd=project))
        entry = os.path.join(path, (Path(path) / ".git").read_text().removeprefix("gitdir: ").strip())
        objects = (await _git("rev-parse", "--path-format=absolute", "--git-path", "objects", cwd=project)).splitlines()[-1]
        await _git("-c", "core.splitIndex=false", f"--git-dir={_own_repository(home)}", f"--work-tree={path}",
                   "read-tree", "-u", "--reset", base, cwd=path, GIT_INDEX_FILE=os.path.join(entry, "index"),
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=json.dumps(objects, ensure_ascii=False))
        record()
    except BaseException:
        await _whole(undo())
        raise


# ---- a run -----------------------------------------------------------------------------------------

def clear(home):
    """Delete the folder of a run, whatever is in it. A symbolic link in its place is removed, not followed."""
    where = Path(home) / "verify"
    if where.is_symlink():
        where.unlink()
    elif where.exists():
        where.chmod(0o700)
        for folder, folders, _ in os.walk(where):  # a read-only folder cannot be emptied; Go's module cache is made of them
            for name in folders:
                inside = os.path.join(folder, name)
                os.path.islink(inside) or os.chmod(inside, 0o700)
        shutil.rmtree(where)


def tidy(home):
    """clear(), after a run and when a hub starts. A failure is logged only: the next run tries again, and fails if it must."""
    try:
        clear(home)
    except OSError as e:
        log.error("the folder of a run was not deleted (%s)", type(e).__name__)


def _shown(tails, where):
    """The end of the output, as it may be stored: redacted before it is cut, and without the run's own folder."""
    raw, cut = b"", False
    for tail in tails:  # what stands before a cut is dropped: the cut may be in the middle of a secret
        raw, cut = (bytes(tail.kept), True) if tail.cut else (raw + bytes(tail.kept), cut)
    text = raw.decode(errors="replace")
    for here in {str(where), os.path.realpath(where)}:
        text = text.replace(f"{here}/repo", ".").replace(here, "<run>")
    text = scrub(text)
    return text[EDGE if cut else 0:][-OUTPUT:]  # the rest of a secret at the edge is not recognized, so it goes too


async def run(home, project, sha, setup, tests, limit):
    """Check one commit out into a folder of its own, run the room's commands on it and delete the folder again."""
    loop, where = asyncio.get_running_loop(), Path(home) / "verify"
    began, tails, step, code = loop.time(), [], "checkout", None

    def left():
        return max(began + limit - loop.time(), 0)

    def ended(state):
        return Ended(state, step, code, loop.time() - began, _shown(tails, where))

    await _whole(asyncio.to_thread(clear, home))
    try:
        repo = where / "repo"
        for folder in (where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700)
        try:
            await _git("clone", "--quiet", "--shared", "--no-checkout", "--", project, str(repo), cwd=where, limit=left(), protocol="file")
            await _git("remote", "remove", "origin", cwd=repo, limit=left())  # the tested code could push to it
            await _git("checkout", "--quiet", "--detach", sha, cwd=repo, limit=left())
        except TimeoutError:
            return ended("timed out")
        env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8",
               "HOME": str(where / "home"), "TMPDIR": str(where / "tmp")}
        for step, line in (("setup", setup), ("tests", tests)):
            if line.strip():
                code, tail = await _execute(["/bin/sh", "-c", line], env, repo, left())
                tails.append(tail)
                if code != 0:
                    return ended("timed out" if code is None else "failed")
        return ended("passed")
    finally:
        await _whole(asyncio.to_thread(tidy, home))
