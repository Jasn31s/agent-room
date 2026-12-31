"""Which words macOS wants for what the sandbox has new. Each line: name | what each form gives."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_room import fence

top = Path(os.path.realpath(tempfile.mkdtemp(dir=Path.home())))
own, other = top / "own", top / "other"
own.mkdir(); other.mkdir()
TOOLS = [*fence.tools(top), os.path.realpath(sys.base_prefix)]
base = fence.RULES.read_text()


def go(line, network="", rules=base, env={}):
    with_ = fence.RULES
    file = top / "changed.sb"; file.write_text(rules)
    fence.RULES = file
    try:
        text = fence.rules((own,), "(net)", TOOLS).replace("(net)", network)
    finally:
        fence.RULES = with_
    done = subprocess.run([*fence.wall(top / "rules", text), "/bin/sh", "-c", line], cwd=own, capture_output=True, text=True, timeout=60,
                          env={"PATH": os.environ["PATH"], "HOME": str(own), "TMPDIR": str(own), **fence.who(own), **env})
    return f"{done.returncode} {(done.stdout + done.stderr).strip()[-260:]!r}"


PY = os.path.realpath(sys.executable)
pipe = f"""{PY} -c 'import socket, sys, os
p = sys.argv[1]
if os.path.lexists(p): os.unlink(p)
s, c = socket.socket(socket.AF_UNIX), socket.socket(socket.AF_UNIX)
s.bind(p); print("bound"); s.listen(); c.connect(p); print("connected")' """
now = f"(allow network-bind network-inbound network-outbound (subpath \"{own}\"))\n"
print("unix, as in rules()   |", go(pipe + str(own / "s")))
plain = lambda: None
for name, form in {"local/remote unix-socket": f'(allow network-bind (local unix-socket (subpath "{own}")))(allow network-inbound (local unix-socket (subpath "{own}")))(allow network-outbound (remote unix-socket (subpath "{own}")))',
                   "with system-socket": f'(allow system-socket)(allow network* (subpath "{own}"))', "nothing": ""}.items():
    print(f"unix, {name} |", go(pipe + str(own / "s"), form))
print("unix, elsewhere       |", go(pipe + str(other / "s")))
for prefix in ("net.routetable.0.0.3.", "net.routetable.0.0.3", "net.routetable", "nothing"):
    text = base.replace('(sysctl-name-prefix "net.routetable.0.0.3.")', f'(sysctl-name-prefix "{prefix}")')
    print(f"sysctl {prefix} |", go(f"{PY} -c 'import socket; print(len(socket.if_nameindex()))'; arp -an; node -e 'console.log(Object.keys(require(\"os\").networkInterfaces()))'", rules=text))
for name, env in {"xcrun_db": {}, "without": {"xcrun_db": ""}}.items():
    print(f"/usr/bin/git, {name} |", go("/usr/bin/git --version; /usr/bin/python3 --version", env=env))
os.symlink("/usr/bin", top / "link")
print("a link on the PATH, unnamed |", go(f"PATH={top}/link; command -v true"))
os.environ["PATH"] = f"{top}/link:{os.environ['PATH']}"
print("a link on the PATH, named   |", go(f"PATH={top}/link; command -v true"))
print("/opt/homebrew/etc |", go("ls /opt/homebrew/etc; head -c 20 /opt/homebrew/etc/ca-certificates/cert.pem; cat /opt/homebrew/etc/gitconfig; git config --list --system | head -2"))
print("java |", go("/usr/libexec/java_home; java -version"))
