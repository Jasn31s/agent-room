"""Everything that runs git or a room's commands (ARCHITECTURE §10.1, M4_PLAN.md). It knows nothing of the hub.

Agents can write to a project's git config, because every linked worktree shares it, and that config can name
programs in more ways than can be listed. So git, as it is run here, never reads it: it sees the project through a
view, a repository of the hub's own that has the project's commits and branches and a config of its own. Nor is git
run inside an agent's worktree, where the agent decides what `.git` says.

Agents can also swap any folder of the project's .git, and any folder beside their worktrees, for a link at any moment.
So git only reads there. What is made there is made through open folders, which no link can redirect, and everything
that is filled or emptied stands in the home until then, where no agent can write.

Four things are deleted here and nothing else: a run's folder, what an unfinished start made or a copy handed over, an unfinished clone, and a
link that a command in the sandbox has put in the place of its own HOME or TMPDIR.
"""
import asyncio
import errno
import hashlib
import logging
import os
import re
import secrets
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path
from typing import NamedTuple

from . import fence, session
from .sanitize import scrub

log = logging.getLogger("agent_room")

# Without Git LFS: it has none of the project's large files in the hub's folders, and would go online for them, to the address that a commit names.
GIT = ("git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.splitIndex=false",
       "-c", "filter.lfs.process=", "-c", "filter.lfs.smudge=", "-c", "filter.lfs.clean=", "-c", "filter.lfs.required=false")
LOOK = 4  # seconds for a git call that takes none: an agent can put a named pipe where git expects a file
WRITE = 300  # seconds for writing the files of a new worktree
CLONE = 1800  # seconds for getting a project
ADDRESS = re.compile(r"(?:https://)?(?:www\.)?([a-z0-9][a-z0-9.-]*\.[a-z]{2,})/([^?#]+)(?:[?#].*)?", re.I)  # and so no name or password in it
ONLINE = ("-c", "credential.helper=", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always")
PROXY = tuple(name for word in ("https_proxy", "all_proxy", "no_proxy") for name in (word, word.upper())) + ("SSL_CERT_FILE", "GIT_SSL_CAINFO")
SHA = re.compile("[0-9a-f]{40}")
FOLDERS = ("verify", "new")  # in the home: the one for runs, and the one where worktrees are made. Whatever is in them is deleted
DEEP = 20  # levels of folders that are open at a time while they are emptied
# A view: its files, and its links into the project. An agent can make a view the common directory of its own worktree: a
# `git config` there would then write this config, if git did not find it locked. Without replaceRefs an agent could have
# git take one commit for another, and with the project's `shallow` it could hide a commit's history.
VIEW = {"HEAD": "ref: refs/heads/none\n", "config.lock": "",
        "config": "[core]\n\trepositoryformatversion = 0\n\tbare = true\n\tuseReplaceRefs = false\n"
                  "[uploadpack]\n\tallowAnySHA1InWant = true\n"}
LINKS = ("objects", "refs", "packed-refs")
ENTRY = ("HEAD", "commondir", "gitdir", "index")  # what a repository keeps about a worktree, as far as it is made here
OUTPUT = 4000          # characters of a run's output that are kept
RAW, EDGE = 1 << 16, 1 << 14  # bytes held while it runs, and how much of their beginning may be half a secret
# The command runs in a session of its own, with no stdin. A watcher beside it reads a pipe that only the hub holds
# open. When that closes, however the hub ended, the watcher kills the whole session, and at least its group if that fails: a trap, because
# the old bash of a Mac stops there if it cannot start one more process.
# It is a grandchild: a test program that waits for all its children would wait for the watcher too. And it ignores the hang-up
# that a terminal sends when the hub that held it has gone (terminal.py): the watcher shares the group of the shell.
# It is not behind the wall, so it leaves the folder first: with a PATH like ".:/bin" an agent's file `cat` would run there.
KILLER = shlex.join((sys.executable, "-I", session.__file__))
WATCHED = f'exec 3<&0; ( (cd /; trap "" HUP; exec >/dev/null 2>&1; cat <&3; trap "kill -KILL 0" EXIT; {KILLER} $$) & ); exec 3<&- </dev/null; exec "$@"'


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


async def _execute(argv, env, cwd, limit=None, fds=(), out=None):
    """Run one program. Returns (exit code, or None at the limit, and its _Tail). Its whole session is gone by then. It gets `fds`, too.
    With `out`, an open file, that gets its output, and the _Tail only its errors."""
    tail, spawning, transport = _Tail(), None, None
    stdin, held = os.pipe()  # `held` is this process's end of the watcher's pipe
    read, stdout = os.pipe()

    async def finish():
        if spawning:
            await asyncio.wait([spawning])  # a cancellation can come while it is being started
        os.close(stdin)
        os.close(stdout)
        if spawning and spawning.exception() is None:
            with suppress(ProcessLookupError, PermissionError):  # macOS says the second while a dead one is in the group
                os.killpg(spawning.result().pid, signal.SIGKILL)  # shortcut: no grace; SIGTERM first when a real suite needs it
            try:
                await asyncio.to_thread(session.kill_all, spawning.result().pid)
            except (OSError, subprocess.SubprocessError) as e:
                log.error("only a command's own process group was killed, because ps could not be run: %s", e)
            await spawning.result().wait()
        if transport:
            await asyncio.wait([tail.closed], timeout=1)  # a process that left the session may hold the output open
            transport.close()
        os.close(held)

    code = None
    try:
        transport, _ = await asyncio.get_running_loop().connect_read_pipe(lambda: tail, os.fdopen(read, "rb", 0))
        spawning = asyncio.ensure_future(asyncio.create_subprocess_exec(
            "/bin/sh", "-c", WATCHED, "sh", *argv, env=env, cwd=cwd, start_new_session=True, pass_fds=fds,
            stdin=stdin, stdout=stdout if out is None else out, stderr=stdout))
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
    if code and text.startswith(("xcode-select: ", "xcrun: ")):  # what macOS has in the place of git until somebody installs it
        raise GitError("this Mac has no git yet. Enter xcode-select --install in Terminal, press Install, and try again when it has finished")
    if code and check:
        name = next(arg for arg in args if not arg.startswith("-") and "=" not in arg)
        lines = text.splitlines() or ["no output"]  # after the reason there can be advice
        raise GitError(f"git {name} failed: {next((line for line in reversed(lines) if line.startswith(('fatal:', 'error:'))), lines[-1])[:200]}")
    return None if code else text


# ---- folders that agents can change --------------------------------------------------------------

def _open(base, *names, make=False):
    """A folder below `base`, opened name by name, so that no link on the way is followed. To be closed by the caller."""
    folder = os.open(base, os.O_RDONLY | os.O_DIRECTORY)
    for name in names:
        try:
            if make:
                with suppress(FileExistsError):
                    os.mkdir(name, dir_fd=folder)
            below = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=folder)
        except OSError as e:
            raise GitError(f"{'/'.join((str(base), *names))} cannot be used: {name} is not a folder, or a link ({e.strerror})") from None
        finally:
            os.close(folder)
        folder = below
    return folder


def _create(folder, name, data):
    """A new file in an open folder. It never replaces one, and does not stay if it could not be written whole."""
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
    except BaseException:
        os.unlink(name, dir_fd=folder)
        raise


def _first_line(path, folder=None):
    """Of a small file in the project's .git. It does not wait: an agent may have put a named pipe there."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK, dir_fd=folder)
    try:
        line = os.read(fd, 4096).decode(errors="replace").split("\n")[0].strip()
    finally:
        os.close(fd)
    if "\0" in line:
        raise GitError(f"{path} cannot be read")
    return line


def _outside(home, *paths):
    """Refuse a project whose .git leads into the hub's home, however that is spelled."""
    home = os.stat(home)
    for path in map(Path, map(os.path.realpath, paths)):
        if any(os.path.samestat(os.stat(p), home) for p in (path, *path.parents) if p.exists()):
            raise GitError("the project's .git leads into Agent Room's own folder")


# ---- the view of a project ---------------------------------------------------------------------

def _git_dirs(project):
    """The project's own git directory and the one that all its worktrees share. They differ if it is a linked worktree itself."""
    own = Path(project) / ".git"
    if own.is_file():
        own = Path(os.path.abspath(Path(project) / _first_line(own).removeprefix("gitdir: ")))
    if not os.path.lexists(own / "commondir"):
        own = Path(os.path.realpath(own))
        return own, own
    shared = Path(os.path.realpath(own.parent.parent))  # not what `commondir` says: an agent can write to that
    if os.path.realpath(own) != str(shared / "worktrees" / own.name):
        raise GitError(f"{own} says that it belongs to another repository (commondir)")
    return Path(os.path.realpath(own)), shared


def _view(home, project):
    """The repository through which git sees the project: its objects and branches, and a config that no agent can write."""
    _, shared = _git_dirs(project)
    _outside(home, shared, *(shared / name for name in LINKS))
    if not (shared / "objects").is_dir():
        raise GitError("the project has no git repository that can be read")
    name = hashlib.sha256(str(shared).encode()).hexdigest()[:16]
    view, folder = Path(home) / "git" / name, _open(home, "git", name, make=True)
    try:
        for name, text in VIEW.items():
            if not (view / name).exists():
                _create(folder, name, text.encode())
        for name in LINKS:
            if not (view / name).is_symlink():
                os.symlink(shared / name, name, dir_fd=folder)
        there = {name: os.readlink(view / name) if name in LINKS else (view / name).read_text() for name in os.listdir(folder)
                 if name in (*VIEW, *LINKS)}
        if there != VIEW | {name: str(shared / name) for name in LINKS} or len(there) != len(os.listdir(folder)):
            raise GitError(f"{view} is not as Agent Room made it, and an agent may have changed it: look at it, then delete it")
    finally:
        os.close(folder)
    return view


async def _commit(view, name):
    """The commit that a full SHA or a full ref names, or None. Only a tag may lead from one object to another: an agent can
    put a tag, or anything, in the place of the commit that a SHA names."""
    try:
        if not SHA.fullmatch(name):
            said = name.startswith("refs/") and await _git(f"--git-dir={view}", "show-ref", "--verify", "--hash", name, cwd=view, check=False)
            sha = _sha(said)
        else:
            sha = name
        commit = sha and _sha(await _git(f"--git-dir={view}", "rev-parse", "--verify", "--quiet", sha + "^{commit}", cwd=view, check=False))
    except ValueError:  # it cannot even be given to a program
        return None
    return commit if commit == sha or name.startswith("refs/tags/") else None


def _sha(said):
    """The SHA that git printed last, after any warnings."""
    last = (said or "").splitlines()[-1:]
    return last[0] if last and SHA.fullmatch(last[0]) else None


def _checked_out(git_dir):
    """The branch or commit that a worktree has checked out, from what the repository keeps about it."""
    return _first_line(git_dir / "HEAD").removeprefix("ref: ")


def _has_history(project):
    if (_git_dirs(project)[1] / "shallow").exists():
        raise GitError("this project does not have its whole history, so nothing in it can be verified: `git fetch --unshallow` gets it")


async def commit(home, project, name):
    """The full SHA of the commit that a branch, a tag, a SHA or the beginning of a SHA names in the project, or None.

    Git's own rules are not used for a name: with them a tag called `main`, which any agent can make, comes before the branch.
    """
    _has_history(project)
    view = _view(home, project)
    if name == "HEAD":  # the view has no checkout of its own
        name = _checked_out(_git_dirs(project)[0])
    names = [name] if SHA.fullmatch(name) or name.startswith("refs/") else [f"refs/{kind}/{name}" for kind in ("heads", "tags", "remotes")]
    begins = []
    if re.fullmatch("[0-9a-f]{7,39}", name):
        begins = (await _git(f"--git-dir={view}", "rev-parse", f"--disambiguate={name}", cwd=view)).split()
    found = {sha for one in names + begins[:1] if (sha := await _commit(view, one))}
    if len(found) > 1 or len(begins) > 1:
        raise GitError(f"{name} names more than one thing in this project: write refs/heads/{name}, refs/tags/{name} or a full SHA")
    return found.pop() if found else None


async def follows(home, project, old, new):
    """Whether the history of a commit holds another one, or is that one."""
    view = _view(home, project)
    return await _git(f"--git-dir={view}", "merge-base", "--is-ancestor", old, new, cwd=view, check=False) is not None


async def head(home, project, branch):
    """The commit that an agent's worktree is on, whatever the agent has checked out there."""
    _has_history(project)
    return await _commit(_view(home, project), _checked_out(_git_dirs(project)[1] / "worktrees" / _entry(branch)))


async def base(home, project, branch):
    """The commit from which an agent's worktree and the project's own checkout went apart."""
    view, own = _view(home, project), await commit(home, project, "HEAD")
    theirs = await head(home, project, branch)
    if since := own and theirs and _sha(await _git(f"--git-dir={view}", "merge-base", own, theirs, cwd=view, check=False)):
        return since
    raise GitError("this agent's work and your project have no common history")


async def clone(home, address, into):
    """Get a public project from GitHub, GitLab or the like, with all of its history. Returns its new folder, <into>/<host>+<owner>+<project>: none lies in
    another one, which could have brought a link in its place.

    Without the human's own settings of git, ssh and the like: there a login can be in many places, and programs that git would start.
    """
    host, parts = (found[1].lower(), found[2].split("/-/")[0].strip("/").split("/")) if (found := ADDRESS.fullmatch(address.strip())) else ("", [])
    if host == "github.com":
        del parts[2:]  # of a file or a branch in it
    if parts:
        parts[-1] = parts[-1].removesuffix(".git")
    if len(parts) < 2 or not all(re.fullmatch(r"\.?\w[\w.-]*", part, re.A) and part.lower() != ".git" for part in parts):
        raise GitError("that is no address of a project, like https://github.com/owner/project")
    folder = os.path.join(into, "+".join((host, *parts)))
    there = GitError(f"you have that project already. To use it as it is there, enter its folder: {folder}")
    if os.path.lexists(folder):
        raise there
    os.close(_open(home, "new", make=True))  # what a hub that was killed leaves there is deleted when the next one starts
    new = tempfile.mkdtemp(dir=Path(home) / "new")
    try:
        await _git(*ONLINE, "clone", "-q", "--", f"https://{host}/{'/'.join(parts)}", f"{new}/it", cwd=new, limit=CLONE, HOME=new, GIT_CONFIG_NOSYSTEM="1",
                   **{name: os.environ[name] for name in PROXY if name in os.environ})
        os.makedirs(into, exist_ok=True)
        try:
            os.rename(f"{new}/it", folder)  # shortcut: the home and the human's own folder must be on one disk
        except OSError:
            if os.path.lexists(folder):  # it was asked for twice
                raise there from None
            raise
    except TimeoutError:
        raise GitError(f"it was not here after {CLONE // 60} minutes") from None
    except GitError as e:
        if "could not read Username" in str(e):
            raise GitError("there is no public project at that address. A private one you can get with GitHub Desktop, and then enter its folder") from None
        raise
    finally:
        await _whole(asyncio.to_thread(_try_delete, new))
    return folder


async def begin(home, folder):
    """See to it that agents can have copies of this folder, and return it. An empty one becomes a project with git. One with files but no commit is left
    to the human: they know which of those an AI may see."""
    if not os.path.isdir(folder):
        raise GitError(f"there is no folder {folder}")
    there = os.path.lexists(os.path.join(folder, ".git"))
    if there and await commit(home, folder, "HEAD"):
        return folder
    if set(os.listdir(folder)) - {".DS_Store", ".git"}:
        raise GitError(f"that folder has files but {'no commit' if there else 'no git'}, and here each real AI works on a copy that git makes. Choose an empty folder, "
                       "or enter this in Terminal, in that folder: git init && git add . && git commit -m Start. What you commit, the AIs can read")
    if not there:
        await _git("init", "--quiet", "--template=", cwd=folder)
    await _git("-c", "user.name=Agent Room", "-c", "user.email=agent-room@localhost", "-c", "commit.gpgsign=false", "commit", "--quiet", "--allow-empty",
               "-m", "Start", cwd=folder)
    return folder


# ---- an agent's worktree -----------------------------------------------------------------------

def place(home, room, name):
    """Where an agent's worktree is: beside the home, by a path without links."""
    above, home = os.path.split(home)
    return f"{os.path.realpath(above)}/{home}-worktrees/{room}/{name}"


def _entry(branch):
    """The name under which the project's repository keeps what it knows about the worktree of this branch."""
    return branch.replace("/", "+")


def _make_writable(name, above):
    """Let a folder's owner empty and move it. It is this folder that changes, and never what a link leads to that has taken its place."""
    try:
        itself = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=above)
    except PermissionError:  # it cannot be read either, so its name is all there is to go by
        try:
            os.chmod(name, 0o700, dir_fd=above, follow_symlinks=False)
        except (NotImplementedError, ValueError):  # Python's words for a link on Linux. A Mac changes the link itself, which does no harm
            raise OSError(errno.ELOOP, "it is a link by now, or this system cannot tell") from None
    else:
        try:
            os.fchmod(itself, 0o700)
        finally:
            os.close(itself)


def _delete(path):
    """Delete a folder in the home, whatever is in it, or what stands in its place. A symbolic link is removed, not followed.

    Each folder is opened in the one above it, and what lies deeper than DEEP is moved to the top. So however deep a run has gone,
    no path is long (a Mac allows 1,024 characters), nothing is done at a great depth, and few folders are open (a Mac allows 256
    files). What cannot be deleted does not keep the rest, and the error says at which step it was.
    """
    moved, failed = [], []

    @contextmanager
    def trying(step):
        try:
            yield
        except FileNotFoundError:
            pass  # it is gone: a process that outlived the run may be tidying up as well
        except OSError as e:
            failed.append(f"{step} failed: {e.strerror}")

    def delete(name, above=None, top=None, level=0):
        with trying("looking at what is there"):
            mode = os.stat(name, dir_fd=above, follow_symlinks=False).st_mode
            if not stat.S_ISDIR(mode):
                with trying("removing a file"):
                    os.unlink(name, dir_fd=above)
                return
            # A folder must be writable to be emptied, and Go's module cache is made of read-only ones. Only the folders are
            # changed: a file can have another name elsewhere, and its mode is that one's too.
            if mode & 0o700 != 0o700:
                with trying("making a folder writable"):
                    _make_writable(name, above)
            if level > DEEP:  # not the others: only one's own folder can be moved, and that can take room on the disk
                with trying("moving a folder to the top"):
                    os.rename(name, up := secrets.token_hex(8), src_dir_fd=above, dst_dir_fd=top)
                    moved.append(up)
                return
            with trying("reading a folder"):
                here = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=above)
                try:
                    for inside in os.listdir(here):
                        delete(inside, here, here if top is None else top, level + 1)
                    while level == 0 and moved:
                        delete(moved.pop(), here, here, 1)
                finally:
                    os.close(here)
            with trying("removing a folder"):
                os.rmdir(name, dir_fd=above)

    delete(path)
    if os.path.lexists(path):
        raise OSError(f"{path} could not be deleted: {failed[0] if failed else 'it is there again'}")


def _try_delete(path):
    """_delete(), where a failure must not hide how something ended. Whoever needs the place next is told that it is taken."""
    try:
        _delete(path)
    except OSError as e:
        log.error("clean-up: %s", e)


def _make_branch(shared, branch, sha):
    """As git does it, with a lock, so that nobody sees half of it. An existing one is left alone."""
    *folders, name = branch.split("/")
    folder = _open(shared, "refs", "heads", *folders, make=True)
    try:
        _create(folder, name + ".lock", sha.encode() + b"\n")
        try:
            os.link(name + ".lock", name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        finally:
            os.unlink(name + ".lock", dir_fd=folder)
    except FileExistsError:
        raise GitError(f"the branch {branch} already exists, and Agent Room does not reuse it: rename or delete it first") from None
    finally:
        os.close(folder)


def _drop_branch(shared, branch, sha):
    """Take _make_branch() back, unless somebody has moved the branch on."""
    *folders, name = branch.split("/")
    folder = _open(shared, "refs", "heads", *folders)
    try:
        _create(folder, name + ".lock", b"")
        try:
            if _first_line(name, folder) == sha:
                os.unlink(name, dir_fd=folder)
        finally:
            os.unlink(name + ".lock", dir_fd=folder)
    finally:
        os.close(folder)


def _make_entry(shared, entry, contents):
    folder = _open(shared, "worktrees", make=True)
    try:
        os.mkdir(entry, dir_fd=folder)
        inside = _open(shared, "worktrees", entry)
        try:
            for name, data in zip(ENTRY, contents, strict=True):
                _create(inside, name, data)
        except BaseException:
            _drop_entry(shared, entry)
            raise
        finally:
            os.close(inside)
    finally:
        os.close(folder)


def _drop_entry(shared, entry):
    folder = _open(shared, "worktrees")
    try:
        inside = _open(shared, "worktrees", entry)
        try:
            for name in ENTRY:
                with suppress(FileNotFoundError):
                    os.unlink(name, dir_fd=inside)
        finally:
            os.close(inside)
        os.rmdir(entry, dir_fd=folder)  # only if nothing else is in it
    finally:
        os.close(folder)


def _move(home, path, tree, back=False):
    """Move a finished worktree from the home to its place, or back."""
    above, root, room, name = str(Path(path).parents[2]), *Path(path).parts[-3:]
    folder = _open(above, root, make=True)
    try:
        if os.fstat(folder).st_uid != os.geteuid():
            raise GitError(f"{above}/{root} is not a directory of this user's own")
        os.fchmod(folder, 0o700)
    finally:
        os.close(folder)
    folder = _open(above, root, room, make=True)
    try:  # shortcut: the home and the folder beside it must be on one disk; copy when somebody links the home to another
        os.rename(name, tree, src_dir_fd=folder) if back else os.rename(tree, name, dst_dir_fd=folder)
    except OSError as e:
        raise GitError(f"the worktree could not be moved to {path}: {e.strerror}") from None
    finally:
        os.close(folder)


async def _free(view, branch):
    """Raise if a branch of the project is in the way of a new one."""
    for other in (await _git(f"--git-dir={view}", "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads/room", cwd=view)).splitlines():
        if f"{other}/".startswith(f"{branch}/") or f"{branch}/".startswith(f"{other}/"):  # a branch cannot be a folder of others
            raise GitError(f"the branch {other} already exists, and Agent Room does not reuse it: rename or delete it first")


async def make_worktree(home, project, path, branch, record):
    """Make an agent's worktree on a new branch, from the commit the project has checked out, then call `record()`.

    This makes what `git worktree add` would make (gitrepository-layout(5)), because that command reads the config that
    agents share. Nothing that exists is reused or overwritten, and an attempt that does not get to its end removes what
    it made. The branch comes first: it reserves the name.
    """
    view, (own, shared), entry = _view(home, project), _git_dirs(project), _entry(branch)
    base = await _commit(view, _checked_out(own))
    if base is None:
        raise GitError("the project has checked out no commit that Agent Room can read")
    for there in (path, shared / "worktrees" / entry):
        if os.path.lexists(there):
            raise GitError(f"{there} already exists, and Agent Room does not reuse it: move or remove it first")
    await _free(view, branch)
    os.close(_open(home, "new", make=True))
    new, undo = Path(tempfile.mkdtemp(dir=Path(home) / "new")), []
    tree, index = new / "tree", new / "index"
    try:
        _make_branch(shared, branch, base)
        undo.append(lambda: _drop_branch(shared, branch, base))
        tree.mkdir()
        await _git(f"--git-dir={view}", f"--work-tree={tree}", "read-tree", "-u", "--reset", base, cwd=tree, limit=WRITE, GIT_INDEX_FILE=str(index))
        # From here on nothing waits, so nothing can come between.
        folder = _open(tree)
        try:
            _create(folder, ".git", f"gitdir: {shared}/worktrees/{entry}\n".encode())
        finally:
            os.close(folder)
        _make_entry(shared, entry, (f"ref: refs/heads/{branch}\n".encode(), b"../..\n", f"{path}/.git\n".encode(), index.read_bytes()))
        undo.append(lambda: _drop_entry(shared, entry))
        _move(home, path, tree)
        undo.append(lambda: _move(home, path, tree, back=True))
        record()
    except BaseException:
        for step in reversed(undo):
            try:
                step()
            except (GitError, OSError) as e:
                log.error("clean-up of an unfinished start: %s", e)
        raise
    finally:
        await _whole(asyncio.to_thread(_try_delete, new))


# ---- the copy of an agent in the sandbox (§10.4) --------------------------------------------------

# What git does in such a copy is up to the agent: it can write the config there. So git only ever runs in it behind the wall.
PACK = 'sha=$(git rev-parse --verify --quiet "$NAME^{commit}") || exit 3\n' \
       '{ echo "$sha"; echo "^$BASE"; } | git pack-objects -q --revs --stdout && echo "$sha" >&2'


async def make_copy(home, project, path, branch, record):
    """Make an agent's copy, a repository of its own that shares nothing with the project, then call `record(commit)`. It has the history of the
    commit that the project has checked out, on a new branch, and none of the project's other branches, settings and logins."""
    _has_history(project)
    view = _view(home, project)
    base = await _commit(view, _checked_out(_git_dirs(project)[0]))
    if base is None:
        raise GitError("the project has checked out no commit that Agent Room can read")
    if os.path.lexists(path):
        raise GitError(f"{path} already exists, and Agent Room does not reuse it: move or remove it first")
    await _free(view, branch)  # else its work could not be brought back
    os.close(_open(home, "new", make=True))
    new = Path(tempfile.mkdtemp(dir=Path(home) / "new"))
    tree = new / "tree"
    try:
        await _git("init", "--quiet", "--template=", str(tree), cwd=new)
        await _git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(view), base, cwd=tree, limit=WRITE)
        await _git("checkout", "--quiet", "-b", branch, base, cwd=tree, limit=WRITE)
        for name in ("user.name", "user.email"):  # behind the wall git cannot read the human's own settings
            await _git("config", name, await _git("config", "--global", "--get", name, cwd=new, check=False) or branch, cwd=tree)
        _move(home, path, tree)
        try:
            record(base)
        except BaseException:
            _move(home, path, tree, back=True)
            raise
    except TimeoutError:
        raise GitError(f"its copy of the project was not made within {WRITE // 60} minutes") from None
    finally:
        await _whole(asyncio.to_thread(_try_delete, new))


async def take(home, project, copy, name, base):
    """The commit that `name` is in an agent's copy, once the project's repository has it too, under no name there. None if there is none.

    What git hands over from behind the wall is a pack. That is only data, and git checks every object in it before the project gets it. `base` is
    the commit that the copy was made from."""
    view, (_, shared) = _view(home, project), _git_dirs(project)
    os.close(_open(home, "new", make=True))
    new = Path(tempfile.mkdtemp(dir=Path(home) / "new"))
    tmp, pack = Path(os.path.realpath(new)) / "tmp", new / "it.pack"
    try:
        tmp.mkdir()
        env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8", "HOME": str(tmp), "TMPDIR": str(tmp), "NAME": name, "BASE": base}
        with pack.open("xb") as out:
            code, tail = await walled(PACK, env, copy, WRITE, (), (tmp,), new / "rules", home, (copy,), out)
        if code == 3:
            return None
        sha = _sha(tail.kept.decode(errors="replace").strip())
        if code != 0 or sha is None:
            raise GitError(f"git could not read the agent's copy of the project: {scrub(tail.kept.decode(errors='replace')).strip()[-200:] or 'it took too long'}")
        if not await _commit(view, sha):
            said = _sha(await _git(f"--git-dir={view}", "index-pack", "--strict", str(pack), cwd=new, limit=WRITE))
            folder = _open(shared, "objects", "pack", make=True)
            try:
                for end in ("pack", "idx"):  # in this order, because git looks for the second. shortcut: read whole; copy in parts for huge ones
                    _create(folder, half := f"tmp_pack_{secrets.token_hex(8)}", (new / f"it.{end}").read_bytes())
                    os.rename(half, f"pack-{said}.{end}", src_dir_fd=folder, dst_dir_fd=folder)  # never half a pack under a name that git reads
            finally:
                os.close(folder)
            if not await _commit(view, sha):
                raise GitError("what the agent's copy handed over is not the commit that it named")
        return sha
    except fence.NoFence as e:
        raise GitError(str(e)) from None
    except TimeoutError:
        raise GitError(f"the agent's commits could not be taken over within {WRITE // 60} minutes") from None
    finally:
        await _whole(asyncio.to_thread(_try_delete, new))


async def set_branch(home, project, branch, sha):
    """Have an agent's branch in the project name this commit. An existing one only moves on: nothing that is on it is lost."""
    view, (own, shared) = _view(home, project), _git_dirs(project)
    old = await _commit(view, f"refs/heads/{branch}")
    if old is None:
        await _free(view, branch)
        return _make_branch(shared, branch, sha)
    if old == sha:
        return None
    if not await follows(home, project, old, sha):
        raise GitError(f"the branch {branch} has commits that this agent's copy no longer has: rename or delete that branch first")
    for place in (own, shared, *(shared / "worktrees").glob("*")):
        if (place / "HEAD").exists() and _checked_out(place) == f"refs/heads/{branch}":
            raise GitError(f"the branch {branch} is checked out: change to another one first, or your files there would be out of step")
    *folders, name = branch.split("/")
    folder = _open(shared, "refs", "heads", *folders, make=True)
    try:
        _create(folder, name + ".lock", sha.encode() + b"\n")
        try:
            with suppress(FileNotFoundError):  # git may keep it in packed-refs, and what stands here comes first
                if _first_line(name, folder) != old:
                    raise GitError(f"the branch {branch} has just moved: try again")
            os.rename(name + ".lock", name, src_dir_fd=folder, dst_dir_fd=folder)
        except BaseException:
            os.unlink(name + ".lock", dir_fd=folder)
            raise
    except FileExistsError:
        raise GitError(f"git is at work on the branch {branch}: try again") from None
    finally:
        os.close(folder)


# ---- a run -----------------------------------------------------------------------------------------

def tidy(home):
    """Delete what a hub that was killed has left in the home: the folder of a run, and worktrees that were being made."""
    for name in FOLDERS:
        _try_delete(Path(home) / name)


def _shown(tails, where):
    """The end of the output, as it may be stored: redacted before it is cut, and without the run's own folder."""
    raw, cut = b"", False
    for tail in tails:  # what stands before a cut is dropped: the cut may be in the middle of a secret
        raw, cut = (bytes(tail.kept), True) if tail.cut else (raw + bytes(tail.kept), cut)
    text = raw.decode(errors="replace")
    # The longer one first: it can end in the other one, as /private/var/... does on a Mac, which is also called /var/... there.
    for here in sorted({str(where), os.path.realpath(where)}, key=len, reverse=True):
        text = text.replace(f"{here}/repo", ".").replace(here, "<run>")
    text = scrub(text)
    return text[EDGE if cut else 0:][-OUTPUT:]  # the rest of a secret at the edge is not recognized, so it goes too


def own_folders(*folders):
    """What a command behind the wall needs beside its work. One that an earlier command made a link or a file instead is a folder again."""
    for folder in folders:
        if folder.is_symlink() or folder.exists() and not folder.is_dir():
            folder.unlink()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)


def _remembered(tmp):
    """What xcrun has found out for the human, for Apple's git and clang behind the wall: else they look again there, for seconds and with complaints."""
    with suppress(OSError, ValueError, GitError):
        known = Path(os.confstr(65537), "xcrun_db").read_bytes()  # _CS_DARWIN_USER_TEMP_DIR
        folder = _open(tmp.parent, tmp.name)  # a command can have put a link there
        try:
            _create(folder, "xcrun_db", known)
        finally:
            os.close(folder)


async def walled(line, env, cwd, limit, closed, write, rules, home, read=(), out=None):
    """_execute() a line behind the wall (§10.3), where it changes the folders in `write` alone, and reads those, `read` and this Mac's tools.
    It reaches the servers on this Mac but those on the ports in `closed`, with None the package stores, and with () nothing. `rules` is where the
    wall's rules are kept. Raises NoFence if the wall does not start, or leaves one of those ports open."""
    refused, loop = set(), asyncio.get_running_loop()
    ends = loop.time() + limit

    def left():
        return max(ends - loop.time(), 0)

    async with fence.gate(refused) if closed is None else nullcontext() as gate:  # it closes with the line: another one could reach it
        network = fence.packages(gate) if closed is None else fence.servers(*closed) if closed else ""
        wall = fence.wall(rules, fence.rules(write, network, (*fence.tools(home), *read)))
        _remembered(Path(env["TMPDIR"]))
        env = {**env, **fence.who(env["TMPDIR"]), **(fence.online(gate) if closed is None else {})}
        code, tail = await _execute([*wall, "/bin/sh", "-c", fence.KNOCK, "sh", *map(str, closed or ())], env, cwd, left())
        if code is None:  # nobody knows yet whether they are closed
            return code, tail
        if code:  # else its exit status would be taken for that of the line
            raise fence.NoFence(f"the sandbox does not start: {scrub(tail.kept.decode(errors='replace')).strip()[-200:]}")
        line = (fence.OWN if closed is None else "") + line  # behind the wall too: what lies there is up to the agent
        code, tail = await _execute([*wall, "/bin/sh", "-c", line], env, cwd, left(), out=out)
        while code is not None and (name := next((n for n, words in fence.UNKNOWN.items() if n in env and words in tail.kept), None)):
            del env[name]  # shortcut: all of the line again, because no setting is for new versions only
            code, tail = await _execute([*wall, "/bin/sh", "-c", line], env, cwd, left(), out=out)
    if refused:  # whatever the exit status: with `npm install | tail` it is that of tail
        tail.data_received(f"\nAgent Room: this may only reach npm and PyPI, and it wanted {', '.join(sorted(refused))}\n".encode())
    return code, tail


async def run(home, project, sha, setup, tests, limit, port=None, alone=False):
    """Check one commit out into a new folder of its own, run the room's commands on it and delete the folder again. With `port`, the hub's, the
    commands are behind the wall (§10.3), and tests reach the other servers on this Mac, unless they are to be `alone`. Raises NoFence if the wall
    does not start: then nothing has run."""
    loop, top = asyncio.get_running_loop(), Path(os.path.realpath(home)) / "verify"
    where = top / secrets.token_hex(8)  # a process that outlived its run knows where that one was, and not this one
    began, tails, step, code = loop.time(), [], "checkout", None

    def left():
        return max(began + limit - loop.time(), 0)

    def ended(state):
        return Ended(state, step, code, loop.time() - began, _shown(tails, where))

    await _whole(asyncio.to_thread(_delete, top))
    try:
        repo = where / "repo"
        for folder in (top, where, where / "home", where / "tmp"):
            folder.mkdir(mode=0o700)
        try:
            # Copied, not borrowed: git gives each object it receives the name of its content, but does not check that of one
            # it finds, and an agent can swap those. Without the tags: agents can make and move them, and the result is to
            # depend on the commit alone. shortcut: all of the history, each time; keep a copy when that is slow.
            await _git("init", "--quiet", str(repo), cwd=where, limit=left())
            await _git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(_view(home, project)), sha, cwd=repo, limit=left())
            # A filter of the user's own does what it is told in files that the commit can bring. Not where the commit is to stay in.
            theirs = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"} if port else {}
            await _git("checkout", "--quiet", "--detach", sha, cwd=repo, limit=left(), **theirs)
        except TimeoutError:
            return ended("timed out")
        env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8",
               "HOME": str(where / "home"), "TMPDIR": str(where / "tmp")}
        for step, line in (("setup", setup), ("tests", tests)):
            if line.strip():
                if port:  # what listens now: setup may have taken long
                    closed = None if step == "setup" else await fence.listening(port) if alone else [port]
                    code, tail = await walled(line, env, repo, left(), closed,
                                              (repo, where / "home", where / "tmp"), where / "rules", home)
                else:
                    code, tail = await _execute(["/bin/sh", "-c", line], env, repo, left())
                tails.append(tail)
                if code != 0:
                    return ended("timed out" if code is None else "failed")
        return ended("passed")
    finally:
        await _whole(asyncio.to_thread(_try_delete, top))
