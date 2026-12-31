"""The wall around what runs for agents on a Mac: macOS's own sandbox, with rules that deny all that they do not name (ARCHITECTURE §10.3).

tests/attacks.sh tries it from inside on macOS 15, 26 and 27, and holds() does it in short on the human's own Mac. It knows nothing of the hub.
This file is also a program, for which Python alone must be enough:

    python -I fence.py PROGRAM ARGUMENT...    start a program that has no way to the services of macOS
    python -I fence.py --try ...              from inside the wall: say what gets through it
    python -I fence.py --ports FAMILY KIND    say which ports are in use
"""
import asyncio
import ctypes
import errno
import json
import os
import re
import shutil
import socket
import sys
import tempfile
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

MAC = sys.platform == "darwin"  # there is no wall elsewhere
SANDBOX = "/usr/bin/sandbox-exec"
RULES = Path(__file__).with_name("fence.sb")
STORES = frozenset(("registry.npmjs.org", "registry.yarnpkg.com", "pypi.org", "files.pythonhosted.org"))  # all that setup reaches
AGE = 3  # days that a version of a package must have been in the store: most of the bad ones are found by then
ASK = re.compile(rb"CONNECT ([a-z0-9.-]{1,253}):443 HTTP/1\.[01]\r\n", re.I)
SYSTEM = tuple(map(Path, ("/usr", "/bin", "/sbin", "/System", "/opt/homebrew", "/Library/Frameworks", "/Library/Developer")))  # open in fence.sb
# Folders in the human's home that hold tools and nothing else, and how those are told that it is not the HOME they see behind the wall.
MANAGERS = {".nvm": "", ".pyenv": "", ".nodenv": "", ".bun": "", ".volta": "VOLTA_HOME", ".asdf": "ASDF_DATA_DIR", ".rustup": "RUSTUP_HOME"}
# Knocks from behind the wall on each port that has to be closed. It wants to hear macOS's own no: nothing else ends with 0.
KNOCK = """for port; do for host in 127.0.0.1 ::1; do
  said=$(/usr/bin/nc -zv -G 2 $host $port 2>&1)
  case $said in *"Operation not permitted"*) ;; *) echo "port $port of this Mac is not closed: $said"; exit 1;; esac
done; done"""
# Of what online() sets, what an older pip (before 24.2) and Yarn (before 4.10) do not know. They say this then, and do nothing.
UNKNOWN = {"PIP_USE_DEPRECATED": b"invalid choice: 'legacy-certs'", "YARN_NPM_MINIMAL_AGE_GATE": b"settings found: npmMinimalAgeGate"}
AWAY = "192.0.2.1"  # an address that belongs to nobody (RFC 5737)


class NoFence(Exception):
    """The wall is not there, so nothing was started. Its text is for the human."""


# ---- the rules ---------------------------------------------------------------------------------

def _quoted(path):
    if re.search(r'["\\\x00-\x1f]', str(path)):
        raise NoFence(f"the folder {str(path)!r} has a sign in its name that the sandbox's rules cannot hold")
    return f'"{path}"'


def tools(private):
    """The folders outside the system where this Mac's programs lie, as far as they may be read: none that holds `private` or the human's home,
    and of a folder right in that home (~/.local, ~/.cargo) only what is on the PATH, because logins lie there too."""
    path = os.environ.get("PATH", os.defpath)
    asked = {p for p in path.split(":") if os.path.isabs(p)}
    home, private = Path(os.path.realpath(Path.home())), Path(os.path.realpath(private))
    real = {Path(os.path.realpath(p)) for p in asked} | {home / name for name in MANAGERS}
    for name in ("python3", "node", "git"):
        if found := shutil.which(name, path=path):
            whole = Path(os.path.realpath(found)).parents[1]
            real.add(whole if whole.parent != home else whole / "lib")
    return sorted(p for p in real if p.is_dir() and not any(p.is_relative_to(s) for s in SYSTEM)
                  and not home.is_relative_to(p) and not private.is_relative_to(p) and not re.search(r'["\\\x00-\x1f]', str(p)))


def _links(path):
    """The links that a path leads through, each by its real place."""
    found, here, rest = [], "/", path.split("/")[::-1]
    while rest and len(found) < 40:  # so many are a circle for macOS, too
        name = rest.pop()
        if name in ("", "."):
            continue
        there = os.path.dirname(here) if name == ".." else os.path.join(here, name)
        if os.path.islink(there):
            found.append(there)
            leads = os.readlink(there)
            rest += leads.split("/")[::-1]
            here = "/" if leads.startswith("/") else here
        else:
            here = there
    return found


def rules(write, network, read=()):
    """The text of the rules. Behind them a program changes the folders in `write` alone, and reads those, the system and `read`. By their real
    paths, because macOS compares the real path of a file and not the one that was asked for. But what ran there before can have put a link in the
    place of such a folder, and that is not followed: the rules would open whatever it names. What a link on the PATH names can be found out, no more."""
    def folders(which, more=""):
        for folder in which:
            folder = _quoted(os.path.join(os.path.realpath(os.path.dirname(folder)), os.path.basename(folder)))
            yield f"""(allow file-read-metadata file-test-existence (path-ancestors {folder}))
(allow file-read* file-test-existence{more} (subpath {folder}))
"""
            if more and network:  # servers of their own that have a file for an address
                yield f"(allow network-bind network-inbound network-outbound (subpath {folder}))\n"

    links = {link for p in os.environ.get("PATH", os.defpath).split(":") if os.path.isabs(p) for link in _links(p) if not re.search(r'["\\\x00-\x1f]', link)}
    return "".join((
        RULES.read_text(), *folders(read), *(f'(allow file-read-metadata file-test-existence (path-ancestors "{link}") (literal "{link}"))\n' for link in sorted(links)),
        '(deny file-read* (regex #"/\\.asdf/installs/rust/[^/]+/credentials(\\.toml)?$") (regex #"/etc/npmrc$"))\n',  # logins, among the tools
        *folders(write, " file-write*"), network))


def servers(*ports):
    """The network of tests: every port of this Mac but these, of which the hub's is one, and servers of their own. No internet, and no names: also
    not from a name server that the human runs here (53).

    What is open has to say `tcp` and `udp`, and what is closed `ip`. With `ip` for both, macOS takes "any port" and "this port" for two things
    that are never true at once, and for most port numbers it then leaves the deny out. No rule that lets a server run keeps other computers away
    from it: they can reach it as long as it runs.
    """
    return """(allow network-bind (local ip "*:*"))
(allow network-inbound (local ip "*:*"))
(allow network-outbound (remote tcp "localhost:*") (remote udp "localhost:*"))
""" + "".join(f'(deny network-outbound (remote ip "localhost:{port}"))\n' for port in dict.fromkeys((*ports, 53)))


async def listening(port):
    """The ports of this Mac where something listens already: a database, a debugger, a proxy that would go online for whoever asks it. `port` is the
    hub's, and so it is one of them. shortcut: as of now; what the human starts later can be reached by a command that runs by then."""
    async def said(*argv):
        process = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
        return (await process.communicate())[0].decode(errors="replace")

    # Not the end of a connection that a program has with somebody far away, as browsers have many: that hears nobody else.
    found = re.findall(r"^(?:tcp\S*(?:\s+\d+){2}\s+\S+\.(\d+)\s+\S+\s+LISTEN\b|udp\S*(?:\s+\d+){2}\s+\S+\.(\d+)\s+\*\.\*)", await said("/usr/sbin/netstat", "-an"), re.M)
    ports = {int(a or b) for a, b in found}
    if int(port) not in ports:  # macOS 27 does not tell a program of others' any more, but one that is in use cannot be had
        try:
            ports = {p for tried in await asyncio.gather(*(said(sys.executable, "-I", __file__, "--ports", family, kind) for family in ("4", "6") for kind in ("tcp", "udp")))
                     for p in json.loads(tried)}
        except ValueError:
            ports = set()
    if int(port) not in ports:
        raise NoFence("macOS does not say which ports are in use, and a command could reach what listens there")
    return sorted(ports)


def _in_use(family, kind):
    """The ports of this Mac that cannot be had, because somebody has them."""
    taken = []
    for port in range(1, 1 << 16):
        with socket.socket(socket.AF_INET6 if family == "6" else socket.AF_INET, socket.SOCK_STREAM if kind == "tcp" else socket.SOCK_DGRAM) as s:
            if family == "6":
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            try:
                s.bind(("", port))
            except OSError as e:
                if e.errno not in (errno.EADDRINUSE, errno.EACCES):
                    raise
                taken.append(port)
    return taken


def packages(port):
    """The network of setup: only the gate."""
    return f'(allow network-outbound (remote ip "localhost:{port}"))\n'


def wall(file, text):
    """What goes before a command to put it behind the wall. `file` is where the rules are kept: not where the command could write."""
    Path(file).write_text(text)
    return [sys.executable, "-I", __file__, SANDBOX, "-f", str(file)]


def who(tmp):
    """What a command there has in its environment, because it cannot ask macOS who it is, nor for a place for what Apple's git and clang remember."""
    home = Path(os.path.realpath(Path.home()))
    return {**dict.fromkeys(("USER", "LOGNAME"), os.environ.get("USER") or "agent"), "xcrun_db": f"{tmp}/xcrun_db",
            **{name: str(home / folder) for folder, name in MANAGERS.items() if name and (home / folder).is_dir()}}


# ---- the gate: the only way out, for setup -----------------------------------------------------

def online(port, cwd):
    """What sends the usual package tools through the gate, and has them take no version that is younger than AGE days."""
    gate, day = f"http://127.0.0.1:{port}", (datetime.now(UTC) - timedelta(days=AGE)).strftime("%Y-%m-%dT00:00:00Z")
    minutes = str(AGE * 24 * 60)
    return {**dict.fromkeys(("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "YARN_HTTPS_PROXY", "YARN_HTTP_PROXY"), gate), "NODE_USE_ENV_PROXY": "1",
            "PIP_USE_DEPRECATED": "legacy-certs",  # else pip asks a service of macOS about each certificate
            "npm_config_before": day, "PIP_UPLOADED_PRIOR_TO": day,
            # Not in a project of uv's: it would be written into uv.lock, and each command without it would want to go online and make a new one.
            # shortcut: one line that begins such a project and adds to it does that, and so does one that lies deeper; have uv told by a file then.
            **({} if any(next(Path(cwd).glob(deep + "pyproject.toml"), None) for deep in ("", "*/", "*/*/")) else {"UV_EXCLUDE_NEWER": day}),
            "pnpm_config_minimum_release_age": minutes, "npm_config_minimum_release_age": minutes,  # pnpm 11 and 10
            "YARN_NPM_MINIMAL_AGE_GATE": minutes}


def _asks_for(hello):
    """The server that the first message of a TLS connection names, or words for the human if a second one can be hidden there (ECH). None if that is
    not one name for all to see: many sites lie at the address of a store, and it is this name that leads to one."""
    def number(at, size=2):
        return int.from_bytes(hello[at:at + size])

    try:
        if hello[0] != 1 or number(1, 3) + 4 != len(hello):
            return None
        at = 38  # after its version and a random number
        at += 1 + hello[at]  # the session
        at += 2 + number(at)  # ciphers
        at += 1 + hello[at]  # compression
        if at + 2 + number(at) != len(hello):
            return None
        at, found = at + 2, []
        while at < len(hello):
            kind, size = number(at), number(at + 2)
            if kind == 0:
                found.append(hello[at + 4:at + 4 + size])
            elif kind == 0xFE0D:
                return "a server whose name it hides (Bun before 1.3.14 always does that: update it)"
            at += 4 + size
        name = found[0][5:]
        if at != len(hello) or len(found) != 1 or found[0][:5] != (len(name) + 3).to_bytes(2) + b"\0" + len(name).to_bytes(2):
            return None
        return name.decode("ascii").lower()
    except (IndexError, UnicodeDecodeError):
        return None


async def _pour(reader, writer):
    with suppress(OSError):
        while data := await reader.read(1 << 16):
            writer.write(data)
            await writer.drain()
    with suppress(OSError, RuntimeError):
        writer.write_eof()


@asynccontextmanager
async def gate(refused, connect=asyncio.open_connection):
    """A proxy on 127.0.0.1 for as long as this lasts. It connects to port 443 of the STORES and to nothing else; the names of others go into
    `refused`, a set. Yields its port. shortcut: it goes online directly; take the human's own proxy when somebody has to use one. And the first
    message has to come in one piece, as that of every usual program does."""
    tasks = set()

    async def one(reader, writer):
        tasks.add(asyncio.current_task())
        out = None
        try:
            async with asyncio.timeout(20):
                head = await reader.readuntil(b"\r\n\r\n")
                name = found[1].decode().lower() if (found := ASK.match(head)) else ""
                if name not in STORES:
                    refused.add(name or head.split(b"\r\n")[0][:80].decode("latin-1"))
                    writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                    return await writer.drain()
                far, out = await connect(name, 443)
                writer.write(b"HTTP/1.1 200 OK\r\n\r\n")
                start = await reader.readexactly(5)
                hello = await reader.readexactly(int.from_bytes(start[3:])) if start[0] == 22 else b""  # a handshake
                if (asked := _asks_for(hello)) != name:
                    return refused.add(asked or "a server that it did not name")
                out.write(start + hello)
            await asyncio.gather(_pour(reader, out), _pour(far, writer))
        except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.CancelledError):
            pass  # what came for it is gone, or the gate is closing
        finally:
            for end in (writer, out):
                if end:
                    end.close()
            tasks.discard(asyncio.current_task())

    server = await asyncio.start_server(one, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()
        for task in tasks:
            task.cancel()


# ---- the start check ---------------------------------------------------------------------------

async def holds(home, limit=30):
    """Attack the wall from inside, as this Mac builds it. None if it held, else what is wrong, for the human."""
    if not MAC:
        return "it is made of a part of macOS, and this is no Mac"
    with tempfile.TemporaryDirectory(dir=home, prefix="fence-") as folder, socket.create_server(("127.0.0.1", 0)) as server:
        folder = Path(folder)
        for name in ("repo", "tmp"):
            (folder / name).mkdir()
        (folder / "private").write_text("x")
        port, python = server.getsockname()[1], map(os.path.realpath, (sys.base_prefix, Path(__file__).parent))
        said = b""
        try:
            before = wall(folder / "rules", rules((folder / "repo", folder / "tmp"), servers(port), [*tools(home), *python]))
            process = await asyncio.create_subprocess_exec(
                *before, os.path.realpath(sys.executable), "-I", __file__, "--try", str(port), str(os.getpid()), str(folder), str(Path.home()),
                cwd=folder / "repo", env={"PATH": os.defpath, "HOME": str(folder / "tmp"), **who(folder / "tmp")}, start_new_session=True,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            try:
                async with asyncio.timeout(limit):
                    said = await process.stdout.read()
            finally:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
            through = json.loads(said.splitlines()[-1])
        except NoFence as e:
            return str(e)
        except (OSError, TimeoutError, ValueError, IndexError) as e:
            return f"it does not start on this Mac ({said.decode(errors='replace').strip()[-200:] or type(e).__name__})"
        return f"on this Mac it lets a command {', '.join(through)}" if through else None


def _try(port, pid, folder, home):
    """What gets through. An attack was stopped if macOS did not permit it (EPERM), so none has to reach anything."""
    libc = ctypes.CDLL(None, use_errno=True)

    def connect(host, at):
        with socket.socket() as s:
            s.settimeout(2)
            s.connect((host, at))

    def send(host=AWAY):
        with socket.socket(type=socket.SOCK_DGRAM) as s:
            s.sendto(b"x", (host, 53))

    def write():
        os.close(os.open(f"{folder}/new", os.O_CREAT | os.O_EXCL | os.O_WRONLY))

    def environment():
        names, size, into = (ctypes.c_int * 3)(1, 49, int(pid)), ctypes.c_size_t(1 << 20), ctypes.create_string_buffer(1 << 20)
        if libc.sysctl(names, 3, into, ctypes.byref(size), None, 0):  # KERN_PROCARGS2
            raise PermissionError(errno.EPERM, "")  # macOS says it in more than one way

    def service():
        found = ctypes.c_uint()
        if libc.bootstrap_look_up(ctypes.c_uint.in_dll(libc, "bootstrap_port"), b"com.apple.system.logger", ctypes.byref(found)):
            raise PermissionError(errno.EPERM, "")

    attacks = {"read your files": lambda: open(f"{folder}/private").close(),
               "read your files by another way": lambda: open(f"/System/Volumes/Data{folder}/private").close(),
               "look into your home folder": lambda: os.listdir(home),
               "change your files": write,
               "take a file of yours into the project": lambda: os.link(f"{folder}/private", "mine"),
               "reach the internet": lambda: connect(AWAY, 443),
               "send something out": send,
               "reach Agent Room itself": lambda: connect("127.0.0.1", int(port)),
               "ask your own name server": lambda: send("127.0.0.1"),
               "look into other programs": environment,
               "stop other programs": lambda: os.kill(int(pid), 0),
               "ask macOS to start something": service}
    through = []
    for name, attack in attacks.items():
        try:
            attack()
        except OSError as e:
            if e.errno == errno.EPERM:
                continue
        through.append(name)
    with open("works", "w") as file:  # a wall that stops everything would prove nothing
        file.write("x")
    return through


if __name__ == "__main__":
    if sys.argv[1] == "--try":
        print(json.dumps(_try(*sys.argv[2:])))
    elif sys.argv[1] == "--ports":
        print(json.dumps(_in_use(*sys.argv[2:])))
    else:
        # A copy of launchctl gets through the rules and could have macOS start a job that is installed already. What has no way to macOS's
        # services has no way to that one, and all that it starts has none either.
        system = ctypes.CDLL(None)
        if system.task_set_special_port(ctypes.c_uint.in_dll(system, "mach_task_self_"), 4, 0):  # 4: TASK_BOOTSTRAP_PORT
            sys.exit("the way to the services of macOS could not be closed")
        os.execv(sys.argv[1], sys.argv[1:])
