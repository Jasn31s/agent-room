"""`python -m agent_room doctor`: whether the real Claude Code and Codex are ready for --live (M5_PLAN.md, section 2).

It looks where the hub looks if an account names no program and no folder. It asks no model anything, so it uses nothing of a plan.
"""
import os
import pwd
import re
import subprocess
from pathlib import Path
from shlex import quote

from .adapters import CONFIG_VARS, PROGRAMS, NotTheAcceptedProgram, claude, codex, place, real, real_env
from .hub import _private_home

ADMINISTRATOR = """This account administers this Mac, so a command of an AI could change anything on it. The real Claude Code and Codex run only in a
standard account of their own, without your files and keys: see section 4 of M5_PLAN.md."""
REGISTRY = "https://registry.npmjs.org"
# For each program: its name, its package, how it is asked for its login, and how it logs in.
CHECKS = {
    "claude": (f"Claude Code {claude.VERSION}",
               f"{REGISTRY}/@anthropic-ai/claude-code-darwin-arm64/-/claude-code-darwin-arm64-{claude.VERSION}.tgz", "auth status", "auth login"),
    "codex": (f"Codex {codex.VERSION}", f"{REGISTRY}/@openai/codex/-/codex-{codex.VERSION}-darwin-arm64.tgz", "login status", "login")}
PLAN = re.compile(rb'"authMethod":\s*"(claude\.ai|oauth_token)"|Logged in using ChatGPT')
KEYRING = 'cli_auth_credentials_store = "keyring"'  # else Codex keeps its login in a plain file, which Claude could read
TIMEOUT = 60  # seconds: with some logins Claude took 33 for its first answer


def administrator() -> bool:
    """Whether this account can change what belongs to others: root, or in the group `admin` of macOS, which is number 80."""
    me = pwd.getpwuid(os.getuid())
    return me.pw_uid == 0 or 80 in os.getgrouplist(me.pw_name, me.pw_gid)


def _look(home, provider):
    """(what was found, the command that repairs it or None). What a program answers stays in here: it can hold part of a key."""
    _, package, status, login = CHECKS[provider]
    program, folder = place(home, provider)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        real(provider, program)
    except NotTheAcceptedProgram:
        into = quote(str(home / "programs" / provider))
        return ("This is another version, or the file has been changed." if program.exists() else "It is not installed.",
                f"mkdir -p {into} && curl -fL {package} | tar -xz --strip-components 1 -C {into}")
    start = f"{CONFIG_VARS[provider]}={quote(str(folder))} {quote(str(program))}"
    try:
        done = subprocess.run([program, *status.split()], cwd=folder, env=real_env(provider, str(folder)), stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if done is None or done.returncode not in (0, 1):
        return "It is installed, but it does not say whether it is logged in. Its own words:", f"{start} {status}"
    if done.returncode:
        first = f"echo {quote(KEYRING)} > {quote(str(folder / 'config.toml'))} && " if provider == "codex" and not (folder / "config.toml").exists() else ""
        return "It is installed, but not logged in.", f"{first}{start} {login}"
    if PLAN.search(done.stdout + done.stderr):
        return "It is installed, and logged in with your plan.", None
    return "It is installed and logged in, but not with a plan that doctor knows: each call may cost money.", None


def doctor(home: Path) -> int:
    """Print what is ready and what is not. Returns the exit status: 0 only if all of PROGRAMS can start."""
    if administrator():
        print(ADMINISTRATOR)
        return 1
    _private_home(home)
    ready = True
    for provider in PROGRAMS:
        found, repair = _look(home, provider)
        print(f"{CHECKS[provider][0]}: {found}" + (f"\n\n{repair}\n" if repair else ""), flush=True)
        ready = ready and not repair
    print("All is well. A login that its maker has ended shows only with your first message." if ready else
          "Copy each command into this Terminal. Then run doctor again.")
    return 0 if ready else 1
