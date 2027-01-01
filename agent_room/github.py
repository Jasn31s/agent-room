"""An agent's work as a pull request on GitHub (ARCHITECTURE §10.5). It knows nothing of the hub.

The login is GitHub's own program's, gh: it signs in, keeps the login, and gives it to git. Nothing of it comes through here.

Agents write the commits, the names of the files and, in some projects, git's settings. So their uncommitted work is committed behind the wall, and
git goes online in a repository that is made here for that one time: it has the project's objects, and nothing else of it. What is pushed is a commit
that the human has just seen, to a repository and a branch that they have seen with it.
"""
import asyncio
import hashlib
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import zipfile
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from . import verify as git
from .sanitize import scrub
from .verify import GitError

SITE = "https://github.com"
VERSION = "2.108.0"  # of gh, where the human has none
PACKAGE = f"{SITE}/cli/cli/releases/download/v{VERSION}/gh_{VERSION}_macOS_arm64.zip"
PACKED = "1d64e18a3b08c9c22109179b4c7e71efee59851afdcf36a67f0dbedbb77dc509"
DEVICE = f"{SITE}/login/device"  # where the human enters the code
CODE = re.compile(r"\b[0-9A-Z]{4}-[0-9A-Z]{4}\b")
PLACE = re.compile(r"(?:https://(?:[^/@\s]*@)?(?:www\.)?github\.com/|(?:ssh://)?git@github\.com[:/])([\w-][\w.-]*/[\w.-]+?)(?:\.git)?/?", re.A | re.I)
NAME = re.compile(r"[\w-][\w.-]*/[\w.-]+", re.A)
ASK, MOVE, SIGN_IN = 30, 300, 900  # seconds: for an answer, for commits on their way, and for the human in their browser
SHOWN = 300  # files, and commits, that the human can look at here
# Whatever a project says, git reads what is in a commit and not what stands beside it about it. And it fetches nothing by itself.
PLAIN = ("-c", "core.commitGraph=false", "-c", "core.alternateRefsCommand=true", "-c", "submodule.recurse=false", "-c", "push.recurseSubmodules=no")
NUMBERS = "--numstat -z --no-renames --no-ext-diff --no-textconv --ignore-submodules=dirty"
# Behind the wall, in the agent's own folder. What it has not committed counts too, and its own index stays as it is.
LOOK = f'''cp "$(git rev-parse --git-path index)" "$TMPDIR/index" && export GIT_INDEX_FILE="$TMPDIR/index" && git add -A &&
git write-tree && git diff --cached {NUMBERS} "$BASE"'''
COMMIT = '''git add -A && { git diff --cached --quiet || git -c core.hooksPath=/dev/null -c commit.gpgSign=false commit --quiet --no-verify -m "$MESSAGE"; }'''


# ---- what an agent has changed ----------------------------------------------------------------

def _changed(said):
    """What git's numbers say: the files, and how many lines came and went."""
    files = []
    for line in said.decode(errors="replace").split("\0")[:-1]:
        added, removed, name = line.split("\t", 2)
        files.append([name, *(None if n == "-" else int(n) for n in (added, removed))])  # None: it is no text
    return {"files": files[:SHOWN], "count": len(files), "added": sum(f[1] or 0 for f in files), "removed": sum(f[2] or 0 for f in files)}


async def _behind_the_wall(home, project, folder, line, **env):
    """One line of ours in an agent's folder. Its own settings of git count there, and reach no further. Returns what it printed."""
    shared = git._git_dirs(project)[1]
    async with _folder(home) as new:
        tmp = Path(os.path.realpath(new)) / "tmp"
        tmp.mkdir()
        # A worktree keeps its index and its commits in the project's .git, which its agent can write to anyway. A copy has a .git of its own
        write = (folder, tmp, *(() if (Path(folder) / ".git").is_dir() else (shared,)))
        env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8", "HOME": str(tmp), "TMPDIR": str(tmp), **env}
        with (new / "out").open("w+b") as out:
            code, tail = await git.walled(line, env, folder, git.WRITE, (), write, new / "rules", home, (), out)
            if code != 0:
                raise GitError(f"git could not read the agent's folder: {scrub(tail.kept.decode(errors='replace')).strip()[-200:] or 'it took too long'}")
            out.seek(0)
            return out.read()


async def changes(home, project, folder, base):
    """What is different in an agent's folder from the commit `base`, and a name for just this state of it."""
    tree, _, numbers = (await _behind_the_wall(home, project, folder, LOOK, BASE=base)).partition(b"\n")
    return {"tree": tree.decode(errors="replace"), **_changed(numbers)}


async def commit_all(home, project, folder, name):
    """Commit what an agent has not committed, as the human who wants it out."""
    who = {}
    for what, usual in (("name", name), ("email", f"{name}@localhost")):
        said = await git._git("config", "--global", "--get", f"user.{what}", cwd=home, check=False) or usual
        who |= {f"GIT_{role}_{what.upper()}": said for role in ("AUTHOR", "COMMITTER")}
    await _behind_the_wall(home, project, folder, COMMIT, MESSAGE=f"Work of {name}", **who)


# ---- gh -------------------------------------------------------------------------------------

def _gh(home):
    """The human's own gh, or the one from install(). None if there is neither."""
    return next((str(p) for p in (shutil.which("gh") or "", Path(home) / "programs/gh/gh") if os.path.isabs(p) and os.path.isfile(p)), None)


def _env():
    kept = ("HOME", "USER", "GH_CONFIG_DIR", "XDG_CONFIG_HOME", "GH_TOKEN", "GITHUB_TOKEN", *git.PROXY)
    return {"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "C", "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "NO_COLOR": "1", "DO_NOT_TRACK": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", **{k: os.environ[k] for k in kept if k in os.environ}}


@asynccontextmanager
async def _folder(home):
    os.close(git._open(home, "new", make=True))
    new = Path(tempfile.mkdtemp(dir=Path(home) / "new"))
    try:
        yield new
    finally:
        await git._whole(asyncio.to_thread(git._try_delete, new))


async def _run(argv, cwd, limit=ASK):
    """(exit status or None at the limit, what it printed, what it complained of)"""
    with tempfile.TemporaryFile() as out:
        code, tail = await git._execute(argv, _env(), cwd, limit, out=out)
        out.seek(0)
        return code, out.read(), scrub(tail.kept.decode(errors="replace")).strip()


class NotSignedIn(Exception):
    pass


async def _api(home, path, fields, body=None):
    """GitHub's answer, as far as jq's `fields` name it. None if it knows no such thing, or does not say so to this human."""
    async with _folder(home) as new:
        more = []
        if body is not None:
            (new / "body").write_text(json.dumps(body))
            more = ["--method", "POST", "--input", str(new / "body")]
        code, said, why = await _run([_gh(home) or "gh", "api", "--hostname", "github.com", path, "--jq", fields, *more], new)
    if code == 0:
        return json.loads(said)
    if code == 4 or "HTTP 401" in why:
        raise NotSignedIn
    if "HTTP 404" in why and body is None:
        return None
    if code is None or "error connecting" in why or "dial tcp" in why:
        raise GitError("GitHub did not answer. Is this computer online?")
    raise GitError(f"GitHub said no: {why.removeprefix('gh: ')[:300]}")


async def who(home):
    """The name of the human on GitHub, or None if they have not connected it."""
    try:
        return _gh(home) and await _api(home, "user", ".login|tojson")
    except NotSignedIn:
        return None


async def install(home):
    """Put GitHub's program gh into the home, if it is the very one that is known here."""
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        raise GitError("GitHub's own program gh is not on this computer. Get it from cli.github.com, then try again")
    async with _folder(home) as new:
        code, _, _ = await _run(["curl", "-fsL", "--proto", "=https", "-o", str(new / "gh.zip"), PACKAGE], new, MOVE)
        if code != 0:
            raise GitError("GitHub's program gh could not be downloaded. Is this Mac online?")
        with open(new / "gh.zip", "rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != PACKED:
                raise GitError("what came is not the gh that Agent Room knows, so it was not installed")
        with zipfile.ZipFile(new / "gh.zip") as package:
            (new / "gh").write_bytes(package.read(f"{Path(PACKAGE).stem}/bin/gh"))
        (new / "gh").chmod(0o755)
        (Path(home) / "programs/gh").mkdir(parents=True, exist_ok=True)
        os.replace(new / "gh", Path(home) / "programs/gh/gh")


async def sign_in(home, told):
    """gh's own login in the browser. `told` gets the code that the human enters there. Returns when they have."""
    if not _gh(home):
        await install(home)
    async with _folder(home) as new:
        with (new / "said").open("w+b") as out:
            login = [_gh(home), "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web", "--skip-ssh-key"]
            running = asyncio.ensure_future(git._execute(["/bin/sh", "-c", 'exec "$@" 2>&1', "sh", *login], _env(), new, SIGN_IN, out=out))
            try:
                while not running.done():
                    if not told.done() and (code := CODE.search((new / "said").read_text(errors="replace"))):
                        told.set_result(code[0])
                    await asyncio.wait([running], timeout=0.2)
                if running.result()[0] != 0:
                    why = scrub((new / "said").read_text(errors="replace")).strip().splitlines()[-1:]
                    raise GitError(f"GitHub was not connected: {why[0][:200] if why and not CODE.search(why[0]) else 'the code was not entered in time. Try again'}")
            finally:
                running.cancel()
                await asyncio.wait([running])


# ---- a pull request -----------------------------------------------------------------------------

async def place(home, project):
    """Which repository on GitHub the project is from: owner/name. An agent can have written it, so the human is shown it."""
    _, shared = git._git_dirs(project)
    address = await git._git("config", "--file", str(shared / "config"), "--get", "remote.origin.url", cwd=home, check=False)
    if not address:
        raise GitError("this project is not on GitHub yet. Put it there first, for example with Publish in GitHub Desktop")
    if not (found := PLACE.fullmatch(address.splitlines()[-1])):
        raise GitError("this project comes from somewhere else than github.com, and Agent Room can only open pull requests there")
    return found[1]


@asynccontextmanager
async def _repository(home, project):
    """A repository for one trip: it has the project's objects, and nothing else of it. Yields what runs git there."""
    git._has_history(project)
    view = git._view(home, project)
    async with _folder(home) as new:
        await git._git("init", "--quiet", "--bare", "--template=", "it", cwd=new)
        (new / "it/objects/info/alternates").write_text(f"{view}/objects\n")
        online = (*git.ONLINE, "-c", f"credential.{SITE}.helper=!{shlex.quote(_gh(home) or 'gh')} auth git-credential")

        async def run(*args, check=True):
            code, said, why = await _run([*git.GIT, *PLAIN, *online, *args], new / "it", MOVE)
            if code is None:
                raise GitError("it took too long. Is this computer online?")
            if code and check:
                lines = [line.strip() for line in why.splitlines() if line.startswith(("remote: ", "fatal: ", " ! ["))]  # the last one only says that it failed
                raise GitError(f"git {args[0]} failed: {' '.join(line.removeprefix('remote: ') for line in lines)[:600] or why[-200:]}")
            return None if code else said
        yield run


async def look(home, project, slug, branch, sha):
    """What a pull request of this commit would hold, and where it would go. NotSignedIn if the human has to connect GitHub first."""
    about = await _api(home, f"repos/{slug}", "{repo:.full_name,private,base:.default_branch,archived,push:.permissions.push}|tojson")
    if about is None or not NAME.fullmatch(about["repo"]):
        raise GitError(f"GitHub shows you no repository {slug}. Is it yours, and are you signed in to the right account?")
    if about.pop("archived") or not about.pop("push"):
        raise GitError(f"you cannot push to {about['repo']}. Ask its owner for the right to write there")
    async with _repository(home, project) as run:
        await run("fetch", "--quiet", "--no-tags", "--no-auto-gc", f"--negotiation-tip={sha}", f"{SITE}/{about['repo']}.git", f"refs/heads/{about['base']}:refs/heads/base")
        since = await run("merge-base", "refs/heads/base", sha, check=False)
        if since is None:
            raise GitError(f"this work and {about['base']} on GitHub have no common history")
        commits = (await run("log", "-z", "--format=%h %s", f"refs/heads/base..{sha}")).decode(errors="replace").split("\0")[:-1]
        changed = _changed(await run("diff", *NUMBERS.split(), since.decode().strip(), sha))
        tree = (await run("rev-parse", f"{sha}^{{tree}}")).decode().strip()
    pulls = await _api(home, f"repos/{about['repo']}/pulls?state=open&head={about['repo'].split('/')[0]}:{branch}", "[.[]|{number,url:.html_url,commit:.head.sha}]|tojson")
    return {**about, "branch": branch, "commit": sha, "tree": tree, "commits": commits[:SHOWN], "more": max(len(commits) - SHOWN, 0), **changed,
            "pull": next((_pull(about["repo"], p) for p in pulls or []), None)}


def _pull(repo, pull):
    if not re.fullmatch(re.escape(f"{SITE}/{repo}/pull/") + r"\d+", pull["url"]):
        raise GitError("GitHub answered with something else than a pull request")
    return pull


async def send(home, project, offer, title, text):
    """Push the commit that look() has shown, and open its pull request if there is none. Returns that."""
    repo = offer["repo"]
    async with _repository(home, project) as run:
        await run("push", "--quiet", "--no-verify", f"{SITE}/{repo}.git", f"{offer['commit']}:refs/heads/{offer['branch']}")
    if offer["pull"]:
        return offer["pull"]
    with suppress(NotSignedIn):
        return _pull(repo, await _api(home, f"repos/{repo}/pulls", "{number,url:.html_url}|tojson",
                                      {"title": title, "body": text, "head": offer["branch"], "base": offer["base"]}))
    raise GitError("your commits are on GitHub, but your login there has just ended: connect GitHub again")
