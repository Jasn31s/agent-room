"""Everything that runs git or a room's commands (ARCHITECTURE §10.1, M4_PLAN.md). It knows nothing of the hub.

Agents can write to a project's git config, because every linked worktree shares it, and that config can name
programs in more ways than can be listed. So git, as it is run here, never reads it: it sees the project through a
view, a repository of the hub's own that has the project's commits and branches and a config of its own. Nor is git
run inside an agent's worktree, where the agent decides what `.git` says.

Two things are deleted here and nothing else: a run's folder, and what an unfinished start made.
"""
import asyncio
import hashlib
import logging
import os
import re
import signal
import subprocess
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple

from .sanitize import scrub

log = logging.getLogger("agent_room")

GIT = ("git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.splitIndex=false")
LOOK = 4  # seconds for a git call that takes none: an agent can put a named pipe where git expects a file
WRITE = 300  # seconds for writing the files of a new worktree
SHA = re.compile("[0-9a-f]{40}")
# The files of a view. An agent can make a view the common directory of its own worktree: a `git config` there would then
# write this config, if git did not find it locked.
VIEW = {"HEAD": "ref: refs/heads/none\n", "config.lock": "",
        "config": "[core]\n\trepositoryformatversion = 0\n\tbare = true\n[uploadpack]\n\tallowAnySHA1InWant = true\n"}
OUTPUT = 4000          # characters of a run's output that are kept
RAW, EDGE = 1 << 16, 1 << 14  # bytes held while it runs, and how much of their beginning may be half a secret
# The command runs in a session of its own, with no stdin. A watcher beside it reads a pipe that only the hub holds
# open. When that closes, however the hub ended, the watcher kills the whole group. It is a grandchild: a test program
# that waits for all its children would wait for the watcher too.
WATCHED = 'exec 3<&0; ( (exec >/dev/null 2>&1; cat <&3; kill -KILL 0) & ); exec 3<&- </dev/null; exec "$@"'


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


async def _git(*args, cwd, limit=LOOK, check=True, **env):
    """What git printed, its warnings first, or None if it failed and `check` is off. Raises TimeoutError at the limit."""
    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": os.path.expanduser("~"), "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", **env}
    code, tail = await _execute([*GIT, *args], env, cwd, limit)
    text = tail.kept.decode(errors="replace").strip()
    if code is None:
        raise TimeoutError
    if code and check:
        name = next(arg for arg in args if not arg.startswith("-"))
        raise GitError(f"git {name} failed: {(text.splitlines() or ['no output'])[-1][:200]}")
    return None if code else text


# ---- the view of a project ---------------------------------------------------------------------

def _first_line(path):
    """Of a small file in the project's .git. It does not wait: an agent may have put a named pipe there."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    try:
        line = os.read(fd, 4096).decode(errors="replace").split("\n")[0].strip()
    finally:
        os.close(fd)
    if "\0" in line:
        raise GitError(f"{path} cannot be read")
    return line


def _new_file(path, text):
    with open(path, "x") as file:  # it never replaces one
        file.write(text)


def _git_dirs(project):
    """The project's own git directory and the one that all its worktrees share. They differ if it is a linked worktree itself."""
    own = Path(project) / ".git"
    if own.is_file():
        own = Path(project) / _first_line(own).removeprefix("gitdir: ")
    shared = own / _first_line(own / "commondir") if (own / "commondir").exists() else own
    return Path(os.path.realpath(own)), Path(os.path.realpath(shared))


def _outside(home, *paths):
    """An agent can plant a link in the project's .git, and what is written through it must not end up in the hub's home."""
    home = os.path.realpath(home)
    if any(os.path.commonpath([home, os.path.realpath(path)]) == home for path in paths):
        raise GitError("the project's .git leads into Agent Room's own folder")


def _view(home, project):
    """The repository through which git sees the project: its objects and branches, and a config that no agent can write."""
    _, shared = _git_dirs(project)
    _outside(home, shared, shared / "objects", shared / "refs")
    if not (shared / "objects").is_dir():
        raise GitError("the project has no git repository that can be read")
    view = Path(home) / "git" / hashlib.sha256(str(shared).encode()).hexdigest()[:16]
    view.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, text in VIEW.items():
        if not (view / name).exists():
            _new_file(view / name, text)
    for name in ("objects", "refs", "packed-refs", "shallow"):
        if not (view / name).is_symlink():
            (view / name).symlink_to(shared / name)
    if any((view / name).read_text() != text for name, text in VIEW.items()):
        raise GitError(f"{view} is not as Agent Room made it, and an agent may have changed it: look at it, then delete it")
    return view


async def _commit(view, ref):
    if ref.startswith("-"):
        return None
    try:
        said = await _git(f"--git-dir={view}", "rev-parse", "--verify", "--quiet", ref + "^{commit}", cwd=view, check=False)
    except ValueError:  # it cannot even be given to a program
        return None
    sha = (said or "").splitlines()[-1:]
    return sha[0] if sha and SHA.fullmatch(sha[0]) else None


async def commit(home, project, ref):
    """The full SHA that a branch, a tag or a commit's name stands for in the project, or None if it names no commit."""
    view, begins = _view(home, project), re.match(r"(HEAD|@)(?![^~^])", ref)
    if begins:  # the view has no checkout of its own
        ref = _checked_out(_git_dirs(project)[0]) + ref[begins.end():]
    return await _commit(view, ref)


def _checked_out(git_dir):
    """The branch or commit that a worktree has checked out, from what the repository keeps about it."""
    return _first_line(git_dir / "HEAD").removeprefix("ref: ")


def _entry(project, branch):
    """Where the project's repository keeps what it knows about the worktree of this branch."""
    return _git_dirs(project)[1] / "worktrees" / branch.replace("/", "+")


async def head(home, project, branch):
    """The commit that an agent's worktree is on, whatever the agent has checked out there."""
    return await _commit(_view(home, project), _checked_out(_entry(project, branch)))


# ---- an agent's worktree -----------------------------------------------------------------------

def _delete(path):
    """Delete a folder whatever is in it, or what stands in its place. A symbolic link is removed, not followed."""
    if os.path.isdir(path) and not os.path.islink(path):  # a read-only folder cannot be emptied; Go's module cache is made of them
        subprocess.run(["chmod", "-R", "u+rwx", "--", str(path)], stderr=subprocess.DEVNULL)
    subprocess.run(["rm", "-rf", "--", str(path)], stderr=subprocess.DEVNULL)
    if os.path.lexists(path):
        raise OSError(f"{path} could not be deleted")


def _try_delete(path):
    """_delete(), where a failure must not hide how something ended. Whoever needs the place next is told that it is taken."""
    try:
        _delete(path)
    except OSError as e:
        log.error("clean-up: %s", e)


async def make_worktree(home, project, path, branch, record):
    """Make an agent's worktree on a new branch, from the commit the project has checked out, then call `record()`.

    This writes what `git worktree add` would write (gitrepository-layout(5)), because that command reads the config
    that agents share. Nothing that exists is reused or overwritten, and an attempt that does not get to its end
    removes what it made.
    """
    root, view, entry = Path(f"{home}-worktrees"), _view(home, project), _entry(project, branch)
    _outside(home, entry, view / "refs/heads" / branch)
    base = await _commit(view, _checked_out(_git_dirs(project)[0]))
    if base is None:
        raise GitError("the project has checked out no commit that Agent Room can read")
    for there in (path, entry):
        if os.path.lexists(there):
            raise GitError(f"{there} already exists, and Agent Room does not reuse it: move or remove it first")
    if await _git(f"--git-dir={view}", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=view, check=False):
        raise GitError(f"the branch {branch} already exists, and Agent Room does not reuse it: rename or delete it first")
    root.mkdir(mode=0o700, exist_ok=True)
    if root.is_symlink() or root.stat().st_uid != os.geteuid():
        raise GitError(f"{root} is not a directory of this user's own")
    root.chmod(0o700)
    ref, made = f"--git-dir={view}", []
    # From nothing, or not at all: a branch that somebody else made meanwhile is not this attempt's to remove.
    branching = asyncio.ensure_future(_git(ref, "update-ref", f"refs/heads/{branch}", base, "0" * 40, cwd=view))

    async def undo():
        for folder in made:
            await asyncio.to_thread(_try_delete, folder)
        if branching.exception() is None:
            with suppress(GitError, OSError):
                await _git(ref, "update-ref", "-d", f"refs/heads/{branch}", base, cwd=view)  # only if it is still there

    try:
        await _whole(branching)
        for folder in (entry, Path(path)):
            folder.parent.mkdir(exist_ok=True)
            folder.mkdir()
            made.append(folder)
        for file, text in ((entry / "HEAD", f"ref: refs/heads/{branch}"), (entry / "commondir", "../.."),
                           (entry / "gitdir", f"{os.path.realpath(path)}/.git"), (Path(path) / ".git", f"gitdir: {entry}")):
            _new_file(file, text + "\n")
        await _git(ref, f"--work-tree={path}", "read-tree", "-u", "--reset", base, cwd=path, limit=WRITE, GIT_INDEX_FILE=str(entry / "index"))
        record()
    except BaseException:
        await _whole(undo())
        raise


# ---- a run -----------------------------------------------------------------------------------------

def tidy(home):
    """Delete the folder of a run, after it and when a hub starts. The next run deletes it too, and fails if it cannot."""
    _try_delete(Path(home) / "verify")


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

    await _whole(asyncio.to_thread(_delete, where))
    try:
        repo = where / "repo"
        for folder in (where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700)
        try:
            # Copied, not borrowed: git gives each object it receives the name of its content, but does not check that of one
            # it finds, and an agent can swap those. shortcut: all of the history, each time; keep a copy when that is slow.
            await _git("init", "--quiet", str(repo), cwd=where, limit=left())
            await _git("fetch", "--quiet", "--no-auto-gc", "--tags", "--update-shallow", str(_view(home, project)), sha, cwd=repo, limit=left())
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
