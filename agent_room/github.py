"""An agent's work as a pull request on GitHub (ARCHITECTURE §10.5). It knows nothing of the hub.

The login is GitHub's own program's, gh: it signs in, keeps the login, and gives it to git. Nothing of it comes through here.

Agents write the commits, the names of the files and, in some projects, git's settings. So their uncommitted work is committed behind the wall, and
git goes online in a repository that is made here for that one time: the commit and its history are copied into it, and nothing else of the project.
What is pushed is a commit that the human has just seen, to a repository and a branch that they have seen with it.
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
ASK, MOVE, SIGN_IN = 200, 300, 960  # seconds: for an answer (gh may renew its login meanwhile, and loses it if it is killed then), for commits on their way, and for the human in their browser
SHOWN, LONG = 300, 2000  # files, and commits, that the human can look at here, and signs of a commit's words
CHECKS = ".github/workflows/"  # what lies there GitHub runs, with the repository's secrets, as soon as it is pushed
NUMBERS = "--numstat -z --no-renames --no-ext-diff --no-textconv --ignore-submodules=dirty"
# What nobody wants in there, if the project has no .gitignore. Git goes by it only for files that are new to it.
ADD = '''printf '%s\\n' .DS_Store .env .env.local node_modules/ .venv/ venv/ __pycache__/ > "$TMPDIR/ignore" && git -c core.excludesFile="$TMPDIR/ignore" add -A'''
# Behind the wall, in the agent's own folder. What it has not committed counts too. Its index and its objects stay as they are.
LOOK = f'''objects="$(git rev-parse --path-format=absolute --git-path objects)" && cp -p "$(git rev-parse --git-path index)" "$TMPDIR/index" && mkdir "$TMPDIR/objects" &&
export GIT_INDEX_FILE="$TMPDIR/index" GIT_OBJECT_DIRECTORY="$TMPDIR/objects" GIT_ALTERNATE_OBJECT_DIRECTORIES="$objects" && {ADD} &&
git write-tree && git diff --cached {NUMBERS} "$BASE"'''
# A command that was stopped can have left its lock there.
COMMIT = '''rm -f "$(git rev-parse --git-path index.lock)"
if [ -n "$(git ls-files -u)" ]; then echo 'it is in the middle of a merge: ask it to finish that' >&2; exit 1; fi
''' + ADD + ''' || exit 1
if git diff --cached --raw HEAD | grep -q '^:000000 160000'; then echo 'it made a repository inside its folder: ask it to delete the .git in there' >&2; exit 1; fi
{ git diff --cached --quiet || git -c core.hooksPath=/dev/null -c commit.gpgSign=false commit --quiet --no-verify -m "$MESSAGE"; }'''


# ---- what an agent has changed ----------------------------------------------------------------

def _changed(said):
    """What git's numbers say: the files, and how many lines came and went. Those that GitHub runs come first, so that none of them is cut off."""
    files = []
    for line in said.decode(errors="replace").split("\0")[:-1]:
        added, removed, name = line.split("\t", 2)
        files.append([name, *(None if n == "-" else int(n) for n in (added, removed))])  # None: it is no text
    files.sort(key=lambda f: not f[0].startswith(CHECKS))
    return {"files": files[:SHOWN], "count": len(files), "added": sum(f[1] or 0 for f in files), "removed": sum(f[2] or 0 for f in files)}


async def _behind_the_wall(home, folder, line, write=(), read=(), **env):
    """One line of ours in an agent's folder. Its own settings of git count there, and can change no more than `write`. Returns what it printed."""
    async with _folder(home) as new:
        tmp = Path(os.path.realpath(new)) / "tmp"
        tmp.mkdir()
        env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8", "HOME": str(tmp), "TMPDIR": str(tmp), **env}
        with (new / "out").open("w+b") as out:
            code, tail = await git.walled(line, env, folder, git.WRITE, (), (tmp, *write), new / "rules", home, (folder, *read), out)
            if code != 0:
                if b"does not have a commit checked out" in tail.kept:
                    raise GitError("the agent made a repository inside its folder: ask it to delete the .git in there")
                why = scrub(tail.kept.decode(errors="replace")).strip()
                raise GitError(f"git could not read the agent's folder: {next((line for line in why.splitlines() if line.startswith('fatal: ')), why[-200:]) or 'it took too long'}")
            out.seek(0)
            return out.read()


async def changes(home, folder, base, project=None):
    """What is different in an agent's folder from the commit `base`, and a name for just this state of it. `project`: the folder is a worktree of that
    one, so git needs to read its .git. What is no worktree has no business there. The hub knows which it is; the folder is what the agent made of it."""
    tree, _, numbers = (await _behind_the_wall(home, folder, LOOK, read=(git._git_dirs(project)[1],) if project else (), BASE=base)).partition(b"\n")
    return {"tree": tree.decode(errors="replace"), **_changed(numbers)}


async def commit_all(home, folder, name):
    """Commit what an agent has not committed in its copy, as the human who wants it out. Not in a worktree: its commits are in the project's .git,
    where the agent can write only with the human's leave, and its settings of git would run there."""
    who = {}
    for what, usual in (("name", name), ("email", f"{name}@localhost")):
        said = await git._git("config", "--global", "--get", f"user.{what}", cwd=home, check=False) or usual
        who |= {f"GIT_{role}_{what.upper()}": said for role in ("AUTHOR", "COMMITTER")}
    await _behind_the_wall(home, folder, COMMIT, write=(folder,), MESSAGE=f"Work of {name}", **who)


# ---- gh -------------------------------------------------------------------------------------

def _gh(home):
    """The human's own gh, or the one from install(). None if there is neither."""
    return next((str(p) for p in (shutil.which("gh") or "", Path(home) / "programs/gh/gh") if os.path.isabs(p) and os.path.isfile(p)), None)


def _env():
    kept = ("HOME", "USER", *git.PROXY)  # no token and no other folder of gh's: a dead token would stand in the way of a new login, and only the usual folder is closed to agents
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
    """The human has to sign in first. With words in it: with another account, and why."""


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
    with suppress(ValueError, LookupError, TypeError):
        why = scrub("; ".join(one["message"] for one in json.loads(said)["errors"])) or why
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
            login = [_gh(home), "auth", "login", "--hostname", "github.com", "--web", "--scopes", "workflow"]  # without it GitHub refuses changes to the project's checks
            running = asyncio.ensure_future(git._execute(["/bin/sh", "-c", 'exec "$@" 2>&1', "sh", *login], _env(), new, SIGN_IN, out=out))
            try:
                while not running.done():
                    if not told.done() and (code := CODE.search((new / "said").read_text(errors="replace"))):
                        told.set_result(code[0])
                    await asyncio.wait([running], timeout=0.2)
                said = scrub((new / "said").read_text(errors="replace")).strip()
                if "in plain text" in said:  # in a file, where an agent outside the sandbox could read it
                    name = re.findall(r"Logged in as ([\w-]+)", said)
                    code, _, _ = await _run([_gh(home), "auth", "logout", "--hostname", "github.com", *(("--user", name[-1]) if name else ())], new)
                    raise GitError("your keychain did not take GitHub's login, so it was not kept. Unlock the keychain, then try again" if code == 0 else
                                   "your keychain did not take GitHub's login, and now it lies in the file ~/.config/gh/hosts.yml. Delete that file, unlock the keychain, then try again")
                if running.result()[0] != 0:
                    why = (said.splitlines() or [""])[-1]
                    raise GitError("the code was not entered within 15 minutes. Get a new one" if running.result()[0] is None or "deadline exceeded" in why or "expired" in why
                                   else f"GitHub was not connected: {why[:200]}")
            finally:
                running.cancel()
                await asyncio.wait([running])


# ---- a pull request -----------------------------------------------------------------------------

async def place(home, project):
    """Which repository on GitHub the project is from: owner/name. An agent can have written it, so the human is shown it."""
    _, shared = git._git_dirs(project)
    address = await git._git("config", "--file", str(shared / "config"), "--get", "remote.origin.url", cwd=home, check=False)
    if not address:
        raise GitError(f"this project is only on this computer so far. In GitHub Desktop (desktop.github.com) choose File, Add Local Repository, pick {project} and press Publish repository. Then try again")
    if not (found := PLACE.fullmatch(address.splitlines()[-1])):
        raise GitError("this project comes from somewhere else than github.com, and Agent Room can only open pull requests there")
    return found[1]


@asynccontextmanager
async def _repository(home, project, sha):
    """A repository for one trip, with this commit and its history. Yields what runs git there. Copied and not borrowed, as in verify.run():
    else an agent could swap an object between what the human sees and what is pushed."""
    git._has_history(project)
    view = git._view(home, project)
    async with _folder(home) as new:
        await git._git("init", "--quiet", "--bare", "--template=", "it", cwd=new)
        await git._git("fetch", "--quiet", "--no-auto-gc", "--no-tags", str(view), sha, cwd=new / "it", limit=MOVE)
        online = (*git.ONLINE, "-c", "push.negotiate=true", "-c", f"credential.{SITE}.helper=!{shlex.quote(_gh(home) or 'gh')} auth git-credential")

        async def run(*args, check=True, fine=(0,)):
            code, said, why = await _run([*git.GIT, *online, *args], new / "it", MOVE)
            if code is None:
                raise GitError("it took too long. Is this computer online?")
            if code not in fine and check:
                lines = [line.strip() for line in why.splitlines() if line.startswith(("remote: ", "fatal: ", " ! ["))]  # the last one only says that it failed
                if "`workflow` scope" in why:
                    raise GitError("your login in GitHub's program gh may not change the project's checks. Enter this in Terminal, then try again: gh auth refresh -h github.com -s workflow")
                raise GitError(f"git {args[0]} failed: {' '.join(line.removeprefix('remote: ') for line in lines)[:600] or why[-200:]}")
            return said if code in fine else None
        yield run


async def look(home, me, project, slug, branch, start, sha):
    """What a pull request of this commit would hold, and where it would go. `me`: the human's name there. `start`: the commit that the agent began with."""
    about = await _api(home, f"repos/{slug}", "{repo:.full_name,private,base:.default_branch,archived,push:.permissions.push}|tojson")
    if about is None or not NAME.fullmatch(about["repo"]):
        raise NotSignedIn(f"GitHub shows {me} no repository {slug}. If it belongs to another account of yours, use that one.")
    if about.pop("archived"):
        raise GitError(f"{about['repo']} is archived on GitHub, so nothing can be pushed there")
    if not about.pop("push"):
        raise NotSignedIn(f"{about['repo']} belongs to somebody else, and {me} can't push to it. Press Fork on its page on GitHub. Then enter this in Terminal, and try again: "
                          f"git -C {shlex.quote(str(project))} remote set-url origin {SITE}/{me}/{about['repo'].split('/')[1]}")
    async with _repository(home, project, sha) as run:
        try:
            await run("fetch", "--quiet", "--no-tags", "--no-auto-gc", f"--negotiation-tip={sha}", f"{SITE}/{about['repo']}.git", f"refs/heads/{about['base']}:refs/heads/base",
                      f"refs/heads/{branch}*:refs/heads/there*")
        except GitError as e:
            raise GitError(f"{about['repo']} on GitHub is still empty. Put your project there first, for example with GitHub Desktop") if "couldn't find remote ref" in str(e) else e
        there = (await run("for-each-ref", "--format=%(refname)", "refs/heads/there*")).decode().split()
        # A branch there can have what this commit has not: the agent has rewritten its work, or somebody has changed it on GitHub. Nothing is forced, so the next name is taken
        n, more = 1, ""
        while f"refs/heads/there{more}" in there and await run("merge-base", "--is-ancestor", f"refs/heads/there{more}", sha, check=False) is None:
            n += 1
            more = f".{n}"  # no agent's name has a dot, so this is no other agent's branch
        branch += more
        since = await run("merge-base", "refs/heads/base", sha, check=False)
        if since is None:
            raise GitError(f"this work and {about['base']} on GitHub have no common history")
        said = (await run("log", "-z", "--format=%h%x00%an <%ae>%x00%B", f"refs/heads/base..{sha}")).decode(errors="replace").split("\0")
        commits = [[short, by, words.strip()] for short, by, words in zip(*[iter(said)] * 3)]
        # What GitHub would make of both. None with a git older than 2.38: then GitHub says it later
        merged, *both = (await run("merge-tree", "--write-tree", "-z", "--name-only", "--no-messages", "refs/heads/base", sha, check=False, fine=(0, 1)) or b"").split(b"\0")
        if not commits or not any(both) and merged == (await run("rev-parse", "refs/heads/base^{tree}")).strip():
            raise GitError(f"merging this would change nothing in {about['base']} on GitHub. It was merged there before, or its changes cancel each other out")
        past = await run("log", "-c", "--format=", "--name-only", "-z", "--no-renames", f"refs/heads/base..{sha}")
        numbers = await run("diff", *NUMBERS.split(), since.decode().strip(), sha)
        now = {line.split(b"\t", 2)[2] for line in numbers.split(b"\0")[:-1]}
        gone = sorted({*past.split(b"\0")} - now - {b""})
        # GitHub runs what is in the branch. So what the project itself has changed or deleted since the agent began counts too
        runs = await run("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--diff-filter=d", "refs/heads/base", sha, "--", CHECKS)
        checks = sorted({name for name in now if name.startswith(CHECKS.encode())} | {*runs.split(b"\0")} - {b""})
        here = (await run("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--diff-filter=d", since.decode().strip(), sha)).split(b"\0")[:-1]
        for i in range(0, len(here), SHOWN):
            kinds = await run("check-attr", "-z", f"--source={sha}", "filter", "--", *map(os.fsdecode, here[i:i + SHOWN]), check=False) or b""  # None with a git older than 2.40
            if large := [name.decode(errors="replace") for name, _, kind in zip(*[iter(kinds.split(b"\0"))] * 3) if kind == b"lfs"]:
                raise GitError(f"this project keeps {large[0]} in Git LFS, which Agent Room can't upload. Push this work yourself")
        view = git._view(home, project)  # the agent can have rewritten the commit that it began with
        began = await git._git(f"--git-dir={view}", "merge-base", start, sha, cwd=view, check=False)
        yours = int(await run("rev-list", "--count", f"refs/heads/base..{began}")) if began else 0
        tree = (await run("rev-parse", f"{sha}^{{tree}}")).decode().strip()
    pulls = await _api(home, f"repos/{about['repo']}/pulls?state=open&head={about['repo'].split('/')[0]}:{branch}", "[.[]|{number,commit:.head.sha}]|tojson")
    return {**about, "branch": branch, "moved": bool(more) and f"refs/heads/there{more}" not in there, "commit": sha, "tree": tree, "more": max(len(commits) - SHOWN, 0), "yours": yours, **_changed(numbers),
            "commits": [[short, by, words if len(words) <= LONG else f"{words[:LONG]}\u2026 and {len(words) - LONG} more signs"] for short, by, words in commits[:SHOWN]],
            **{what: [name.decode(errors="replace") for name in names[:SHOWN]] for what, names in (("checks", checks), ("gone", gone), ("both", [name for name in both if name]))},
            "checks_count": len(checks), "gone_count": len(gone), "both_count": len(both) - both.count(b""),
            "pull": next((_pull(about["repo"], p) for p in pulls or []), None)}


def _pull(repo, pull):
    return {**pull, "url": f"{SITE}/{repo}/pull/{int(pull['number'])}"}


async def send(home, project, offer, title, text):
    """Push the commit that look() has shown, and open its pull request if there is none. Returns that."""
    repo = offer["repo"]
    async with _repository(home, project, offer["commit"]) as run:
        await run("push", "--quiet", "--no-verify", f"{SITE}/{repo}.git", f"{offer['commit']}:refs/heads/{offer['branch']}")
    if offer["pull"]:
        return offer["pull"]
    with suppress(NotSignedIn):
        return _pull(repo, await _api(home, f"repos/{repo}/pulls", "{number}|tojson",
                                      {"title": title, "body": text, "head": offer["branch"], "base": offer["base"]}))
    raise GitError("your commits are on GitHub, but your login there has just ended: connect GitHub again")
