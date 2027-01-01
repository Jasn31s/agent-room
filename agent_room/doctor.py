"""`python -m agent_room doctor`: whether the real Claude Code and Codex are ready for --live (M5_PLAN.md, section 2).

It looks where the hub looks if an account names no program and no folder. It asks no model anything, so it uses nothing of a plan.
The Mac app (app/ais.js) has no terminal to copy a command into. There install() and sign_in() do what the commands do, and approve() what
the human would do on the page then.
"""
import hashlib
import json
import os
import pwd
import re
import select
import signal
import subprocess
import tempfile
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import partial
from pathlib import Path
from shlex import join, quote

from .adapters import CONFIG_VARS, PROGRAMS, NotTheAcceptedProgram, claude, codex, place, real, real_env
from .hub import _private_home

ADMINISTRATOR = """This account administers this Mac, so a command of an AI could change anything on it. Here the real Claude Code and Codex work only with
Turbo, in the sandbox, and in projects with git. For the other access levels use a standard account."""
REGISTRY = "https://registry.npmjs.org"
# For each program: its name, its package, how it is asked for its login, and how it logs in.
CHECKS = {
    "claude": (f"Claude Code {claude.VERSION}",
               f"{REGISTRY}/@anthropic-ai/claude-code-darwin-arm64/-/claude-code-darwin-arm64-{claude.VERSION}.tgz", "auth status", "auth login"),
    "codex": (f"Codex {codex.VERSION}", f"{REGISTRY}/@openai/codex/-/codex-{codex.VERSION}-darwin-arm64.tgz", "login status", "login")}
# The SHA-256 of these two packages: they hold more programs than the one that real() looks at.
PACKED = {"claude": "bb345530426aaeb2bf1b40647c33735f4f14af0ba16f0ff03e4e618aa07310ee",
          "codex": "d1aceda1320d5ef95be559d97745e5d3c9034989377f0840efa3bd6b3c5c0e94"}
FOR_THE_APP = [["doctor", "--json"], ["install", "claude"], ["install", "codex"],
               ["sign-in", "claude", "plan"], ["sign-in", "claude", "key"], ["sign-in", "codex", "plan"], ["sign-in", "codex", "key"]]
PLAN = re.compile(rb'"authMethod":\s*"claude\.ai"|Logged in using ChatGPT')
KEYRING = 'cli_auth_credentials_store = "keyring"'  # else Codex keeps its login in a plain file, which Claude could read
KEYS = {"claude": re.compile(r"sk-ant-(?!admin|oat|ort|sid)[\w-]{20,500}", re.ASCII), "codex": re.compile(r"sk-(?!ant-|admin-|or-)[\w-]{20,500}", re.ASCII)}  # not the ones for administrators, or of a plan
# Where each maker says for nothing whether it knows a key, and how it wants to be told it.
MAKERS = {"claude": ("Anthropic", "https://api.anthropic.com/v1/models", ("x-api-key: {}", "anthropic-version: 2023-06-01")),
          "codex": ("OpenAI", "https://api.openai.com/v1/models", ("Authorization: Bearer {}",))}
SECURITY = "/usr/bin/security"  # macOS's own program for the Keychain
TIMEOUT = 60  # seconds: with some logins Claude took 33 for its first answer


def administrator() -> bool:
    """Whether this account can change what belongs to others: root, or in the group `admin` of macOS, which is number 80."""
    me = pwd.getpwuid(os.getuid())
    return me.pw_uid == 0 or 80 in os.getgrouplist(me.pw_name, me.pw_gid)


def _ask(command, **how):
    """What it answers: its exit status and all that it prints. The human can end the program itself in their terminal."""
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT, **how)
    return done.returncode, done.stdout + done.stderr


def _ask_for_the_app(command, **how):
    with tempfile.TemporaryFile() as said:
        code = _run(command, TIMEOUT, stdout=said, stderr=said, **how)
        said.seek(0)
        return code, said.read()


def _look(home, provider, ask=_ask):
    """(its state in one word, what was found, the command that repairs it or None). What a program answers stays in here: it can
    hold part of a key."""
    _, package, status, login = CHECKS[provider]
    program, folder = place(home, provider)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        real(provider, program)
    except NotTheAcceptedProgram:
        into = quote(str(home / "programs" / provider))
        return ("missing", "This is another version, or the file has been changed." if program.exists() else "It is not installed.",
                f"mkdir -p {into} && curl -fL {package} | tar -xz --strip-components 1 -C {into}")
    start = f"{CONFIG_VARS[provider]}={quote(str(folder))} {quote(str(program))}"
    try:
        code, said = ask([program, *status.split()], cwd=folder, env=real_env(provider, str(folder)))
    except (OSError, subprocess.TimeoutExpired):
        code = None
    if code not in (0, 1):
        return "silent", "It is installed, but it does not say whether it is logged in. Its own words:", f"{start} {status}"
    if code:
        first = f"echo {quote(KEYRING)} > {quote(str(folder / 'config.toml'))} && " if provider == "codex" and not (folder / "config.toml").exists() else ""
        return "out", "It is installed, but not logged in.", f"{first}{start} {login}"
    if PLAN.search(said):
        return "plan", "It is installed, and logged in with your plan.", None
    return "paid", "It is installed and logged in, but not with a plan that doctor knows: each call may cost money.", None


def doctor(home: Path) -> int:
    """Print what is ready and what is not. Returns the exit status: 0 only if all of PROGRAMS can start."""
    if administrator():
        print(ADMINISTRATOR + "\n")
    _private_home(home)
    ready = True
    for provider in PROGRAMS:
        _, found, repair = _look(home, provider)
        print(f"{CHECKS[provider][0]}: {found}" + (f"\n\n{repair}\n" if repair else ""), flush=True)
        ready = ready and not repair
    print("All is well. A login that its maker has ended shows only with your first message." if ready else
          "Copy each command into this Terminal. Then run doctor again.")
    return 0 if ready else 1


def for_the_app(home: Path, what, provider, how="plan") -> str:
    """One of FOR_THE_APP. Returns what the app reads, or raises SystemExit with what the human reads."""
    _private_home(home)
    if what == "doctor":
        with ThreadPoolExecutor() as pool:
            found = list(pool.map(partial(_look, home, ask=_ask_for_the_app), PROGRAMS))
        (home / "connected.new").write_text(json.dumps({p: state for p, (state, *_) in zip(PROGRAMS, found, strict=True) if state in ("plan", "paid")}))  # Hub.connected() reads it
        os.replace(home / "connected.new", home / "connected")
        return json.dumps({p: {"name": CHECKS[p][0], "state": state, "said": said.removesuffix(" Its own words:")}
                           for p, (state, said, _) in zip(PROGRAMS, found, strict=True)})
    try:
        (install if what == "install" else partial(sign_in, how=how))(home, provider)
    except NotTheAcceptedProgram:
        raise SystemExit("This is not the version that Agent Room knows. Install it again.") from None
    if what == "sign-in":
        (home / "connected").unlink(missing_ok=True)  # another account may pay now, and the human can cancel the look that says which
    return ""


def _run(command, timeout=None, reads=None, **how) -> int:
    """Its exit status. If this program's own input ends first, it is ended: the app has gone, or its human has pressed Cancel. A key it `reads`
    and does not get as an argument, because those can be seen by every program."""
    process = subprocess.Popen(command, start_new_session=True, stdin=subprocess.PIPE, **{"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, **how})
    with suppress(BrokenPipeError), process.stdin:  # it has ended without reading it
        process.stdin.write((reads or "").encode())
    until = timeout and time.monotonic() + timeout
    try:
        while process.poll() is None:
            if until and time.monotonic() > until:
                raise subprocess.TimeoutExpired(command, timeout)
            if select.select([0], [], [], 0.2)[0] and not os.read(0, 4096):
                raise SystemExit("Cancelled.")
        return process.returncode
    finally:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            if process.returncode is None:
                os.killpg(process.pid, sig)  # and what it has started
                with suppress(subprocess.TimeoutExpired):
                    process.wait(5)


def install(home, provider):
    """Put the accepted version where the hub looks for it. Only a package that is whole and the right one takes the place of what is there."""
    programs = home / "programs"
    programs.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="new-", dir=programs) as new:
        package, into, old = Path(new, "package.tgz"), Path(new, "into"), Path(new, "old")
        into.mkdir()
        if _run(["curl", "-fsL", "--proto", "=https", "-o", package, CHECKS[provider][1]]):
            raise SystemExit("The download did not work. Is this Mac online, and is there room on its disk?")
        with open(package, "rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != PACKED[provider]:
                raise SystemExit("What came is not the package that Agent Room knows. Nothing was installed.")
        if _run(["tar", "-xzf", package, "--strip-components", "1", "-C", into]):
            raise SystemExit("The package could not be unpacked. Is there room on the disk? Nothing was installed.")
        real(provider, into / PROGRAMS[provider][0])
        with suppress(FileNotFoundError):
            (programs / provider).rename(old)
        into.rename(programs / provider)


def sign_in(home, provider, how):
    """`plan`: start the maker's own login, which opens the maker's page in the browser. The answer goes from there to the maker's program, and
    nothing of it comes through here. `key`: the first line of the input is an API key, and it goes into the Keychain. One takes the other's place."""
    program, folder = place(home, provider)
    program = real(provider, program)
    folder.mkdir(parents=True, exist_ok=True)
    key = _typed(provider) if how == "key" else None
    if key:
        _known(provider, key)
    if provider == "codex":
        settings = folder / "config.toml"
        if not settings.exists():
            settings.write_text(KEYRING + "\n")
        with suppress(tomllib.TOMLDecodeError):
            if tomllib.loads(settings.read_text()).get("cli_auth_credentials_store") == "keyring":
                settings = None
        if settings:
            raise SystemExit(f"Codex would keep its login in a file that every program can read. Write this into {settings} first: {KEYRING}")
    if not key or provider == "codex":
        if _run([program, *CHECKS[provider][3].split(), *(["--with-api-key"] if key else [])], cwd=folder, env=real_env(provider, str(folder)), reads=key):
            raise SystemExit("The login did not come to its end.")
    if provider == "claude":
        _claude_key(folder, key)


def _typed(provider):
    """The API key that the human has typed into the app."""
    key = b""
    while not key.endswith(b"\n") and len(key) < 4096 and (more := os.read(0, 4096)):
        key += more
    if not KEYS[provider].fullmatch(key := key.decode(errors="replace").strip()):
        raise SystemExit({"claude": "This is not an API key for Claude. It begins with sk-ant-, but not with sk-ant-admin or sk-ant-oat.",
                          "codex": "This is not an API key of OpenAI's. It begins with sk-, but not with sk-admin-."}[provider])
    return key


def _known(provider, key):
    """Ask its maker about the key: with a wrong one Claude Code would try again for minutes before it says so. Only a clear no counts. Without a network,
    or with a key that may not ask this, the first message shows whether it works."""
    maker, address, headers = MAKERS[provider]
    _, said = _ask_for_the_app(["curl", "-s", "--proto", "=https", "--max-time", "20", "-w", "%{http_code}", "-K", "-", address],
                               reads="".join(f'header = "{header.format(key)}"\n' for header in headers))
    if b"anthropic-workspace-id" in said:
        raise SystemExit("This key is for your whole organization, and Claude Code needs one for a single workspace. Make a new key, and choose a workspace under Scope.")
    if said.endswith(b"401"):
        raise SystemExit(f"{maker} does not accept this key. It may have expired, or a part of it is missing. Copy all of it, or make a new one.")


def _claude_key(folder, key):
    """Claude Code asks the command `apiKeyHelper` in its settings for the key, and that counts before its login. The key itself is in the Keychain,
    where Claude Code keeps its login too. Without a key both go."""
    path, name = folder / "settings.json", f"agent-room-claude-{hashlib.sha256(str(folder).encode()).hexdigest()[:8]}"
    item = ["-a", "agent-room", "-s", name]
    helper = [SECURITY, "find-generic-password", *item, "-w"]
    try:
        settings = json.loads(path.read_text()) if path.exists() else {}
        had = settings.pop("apiKeyHelper", None)
    except (ValueError, TypeError, AttributeError):
        raise SystemExit(f"Agent Room can't read Claude Code's settings in {path}. Repair or remove that file first.") from None
    if key:
        _run([SECURITY, "-i"], TIMEOUT, reads=f"add-generic-password -U {join(item)} -X {key.encode().hex()}\n")
        if _ask_for_the_app(helper) != (0, f"{key}\n".encode()):
            raise SystemExit("The key could not be put into your Keychain.")
        settings["apiKeyHelper"] = join(helper)
    else:  # also if there is no helper: a save that was cancelled can have left it
        _run([SECURITY, "delete-generic-password", *item], TIMEOUT)
    if key or had:
        new = folder / "settings.new"
        new.write_text(json.dumps(settings, indent=2))
        os.replace(new, path)


def approve(hub, provider):
    """The human has signed in to this program in the Mac app and turned it on there, so its account is added and approved, also in the place of another
    one: the app's box has said which one pays. That other one is no longer approved even if this one can't be yet, because a crash has left an agent."""
    known = hub.db.execute("SELECT p.name, p.binary_path, p.config_dir, l.provider IS NOT NULL AS approved FROM profiles p "
                           "LEFT JOIN provider_locks l ON l.profile_id=p.id WHERE p.provider=? ORDER BY approved DESC, p.id", (provider,)).fetchall()
    one = next((one for one in known if not one["binary_path"] and not one["config_dir"]), None)
    if one and one["approved"]:
        return
    hub.db.execute("DELETE FROM provider_locks WHERE provider=?", (provider,))
    name = one and one["name"]
    if not name:
        name = "personal" if "personal" not in [one["name"] for one in known] else "personal-real"
        hub.add_profile(provider, name)
    hub.lock_provider(provider, name)
