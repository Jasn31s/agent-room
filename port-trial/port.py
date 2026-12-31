# What decides whether a deny rule keeps a port closed? One question after the other.
import collections, ctypes, hashlib, os, platform, socket, subprocess, sys, tempfile, time
from pathlib import Path
import fence

INSIDE = r"""
import socket, sys
s = socket.socket()
try:
    s.connect((sys.argv[2] if len(sys.argv) > 2 else "127.0.0.1", int(sys.argv[1]))); print("THROUGH")
except OSError as e: print(f"{type(e).__name__}:{e.errno}")
"""
SERVE = '(allow network-bind (local ip "*:*"))\n(allow network-inbound (local ip "*:*"))\n'
OPEN = '(allow network-outbound (remote ip "localhost:*"))\n'
D = '(deny network-outbound (remote ip "localhost:{p}") (remote ip "*:{p}") (remote tcp "localhost:{p}"))\n'
FORMS = {
    "deny after": SERVE + OPEN + D,
    "deny, no servers": OPEN + D,
    "deny before": SERVE + D + OPEN,
    "deny on both sides": SERVE + D + OPEN + D,
    "not": SERVE + '(allow network-outbound (require-all (remote ip "localhost:*") (require-not (remote ip "localhost:{p}")) (require-not (remote ip "*:{p}")) (require-not (remote tcp "localhost:{p}"))))\n',
    "tcp only": SERVE + '(allow network-outbound (remote tcp "localhost:*"))\n(deny network-outbound (remote tcp "localhost:{p}"))\n',
    "all, then deny": SERVE + '(allow network-outbound)\n(deny network-outbound (remote ip "localhost:{p}") (remote tcp "localhost:{p}"))\n',
    "with 53": SERVE + OPEN + D + '(deny network-outbound (remote ip "localhost:53") (remote ip "*:53") (remote tcp "localhost:53"))\n',
    "deny all": SERVE + '(deny network-outbound (remote ip "localhost:*"))\n',
    "only another": SERVE + '(allow network-outbound (remote ip "localhost:1234"))\n',
}
work = Path(tempfile.mkdtemp(dir=Path.home())); (work / "w").mkdir()
PY = os.path.realpath(sys.executable)
base = [os.path.realpath(sys.base_prefix), "/Library/Developer"]


def text(form, p):
    return fence.rules((work / "w",), FORMS[form].replace("{p}", str(p)), base)


def ask(rules, p, launcher=True, client=None, host="127.0.0.1"):
    before = fence.wall(work / "rules", rules)
    out = subprocess.run([*(before if launcher else before[3:]), *(client or [PY, "-I", "-c", INSIDE, str(p), host])], cwd=work / "w", capture_output=True, text=True, env={"PATH": os.defpath})
    return (out.stdout + out.stderr).strip()[-120:].replace("PermissionError:1", "closed") or f"exit {out.returncode}"


print(platform.mac_ver()[0], platform.machine(), sys.version.split()[0], flush=True)
print("--- 1. the same port and rule, ten times")
for _ in range(4):
    with socket.create_server(("127.0.0.1", 0)) as s:
        p = s.getsockname()[1]
        print(p, hex(p), [ask(text("deny after", p), p) for _ in range(10)], flush=True)
print("--- 2. each form, on 24 ports")
for form in FORMS:
    seen, ports = collections.Counter(), []
    for _ in range(24):
        with socket.create_server(("127.0.0.1", 0)) as s:
            p = s.getsockname()[1]
            got = ask(text(form, p), p); seen[got] += 1
            if got == "closed": ports.append(p)
    print(f"{form:20}", dict(seen), "closed:", ports, flush=True)
print("--- 3. ports that are chosen")
row = []
for p in (80 * 100 + 80, 3000, 5432, 9999, 10000, 20000, 32767, 32768, 40000, 49151, 49152, 50000, 55555, 60000, 65535):
    try:
        with socket.create_server(("127.0.0.1", p)): row.append((p, ask(text("deny after", p), p)))
    except OSError as e: row.append((p, str(e)))
print(row, flush=True)
print("--- 4. a server of another process, that is there for 3 seconds; without the launcher; nc instead of Python; ::1")
other = subprocess.Popen([PY, "-c", "import socket,time\ns=socket.create_server(('127.0.0.1',0));print(s.getsockname()[1],flush=True);time.sleep(600)"], stdout=subprocess.PIPE, text=True)
p = int(other.stdout.readline()); time.sleep(3)
t = text("deny after", p)
print(p, "other process", ask(t, p), "| no launcher", ask(t, p, launcher=False), "| nc", ask(t, p, client=["/usr/bin/nc", "-zv", "-G", "2", "127.0.0.1", str(p)]), "| localhost", ask(t, p, host="localhost"))
other.kill()
print("--- 5. the compiled rules")


class Compiled(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]


try:
    lib = ctypes.CDLL("libsandbox.1.dylib"); lib.sandbox_compile_string.restype = ctypes.POINTER(Compiled)
    lib.sandbox_compile_string.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)]

    def compiled(t):
        why = ctypes.c_char_p(); c = lib.sandbox_compile_string(t.encode(), None, ctypes.byref(why))
        return ctypes.string_at(c.contents.data, c.contents.size) if c else (why.value or b"")
    one, again, two = compiled(text("deny after", 50000)), compiled(text("deny after", 50000)), compiled(text("deny after", 50001))
    print("the same text gives the same:", one == again, len(one), len(two))
    diff = [i for i, (a, b) in enumerate(zip(one, two)) if a != b]
    print("bytes that differ for 50000 and 50001:", [(i, one[i - 2:i + 3].hex(), two[i - 2:i + 3].hex()) for i in diff[:20]], len(diff))
    kinds = collections.Counter(hashlib.sha256(compiled(text("deny after", 50000))).hexdigest()[:8] for _ in range(30)); print("30 times:", dict(kinds))
except Exception as e:
    print(repr(e))
