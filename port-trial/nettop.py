"""A trial: does nettop (macOS 27) or netstat (before) tell a standard account of every port that listens, each time?"""
import os, re, socket, subprocess, sys, time
NETTOP = re.compile(r"(?:tcp|udp)[46] \S*[:.](\d+)<->\*[:.]\*,", re.M)
NETSTAT = re.compile(r"^(?:tcp\S*(?:\s+\d+){2}\s+\S+\.(\d+)\s+\S+\s+LISTEN\b|udp\S*(?:\s+\d+){2}\s+\S+\.(\d+)\s+\*\.\*)", re.M)
HOLD = """import socket, time
s = []
for f, h in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET, ""), (socket.AF_INET6, "::1"), (socket.AF_INET6, "::")):
    for k in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
        for _ in range(5):
            x = socket.socket(f, k); x.bind((h, 0)); s.append(x)
            if k == socket.SOCK_STREAM: x.listen()
print(*(x.getsockname()[1] for x in s), flush=True); time.sleep(900)"""
run = lambda *argv, **how: subprocess.run(argv, capture_output=True, text=True, stdin=subprocess.DEVNULL, **how)
py = "/usr/bin/python3"
print(os.uname().release, flush=True)
print(run("sudo", "-n", "sysadminctl", "-addUser", "plain", "-password", "plain-1234").stderr[-300:])
print(run("id", "plain").stdout)
want = {}
for who, argv in {"mine": [py], "root's": ["sudo", "-n", py], "another account's": ["sudo", "-n", "-u", "plain", py]}.items():
    p = subprocess.Popen([*argv, "-c", HOLD], stdout=subprocess.PIPE, text=True, cwd="/"); want[who] = set(map(int, p.stdout.readline().split()))
def look(name, pattern, *argv, times=1):
    miss, took, more = {}, [], 0
    for _ in range(times):
        t = time.time(); done = run(*argv, cwd="/"); took.append(time.time() - t)
        found = {int(next(filter(None, m.groups()))) for m in pattern.finditer(done.stdout)}
        for who, ports in want.items():
            if ports - found: miss.setdefault(who, []).append(len(ports - found))
    print(f"{name} | {times} times | {sum(took) / times:.2f} s, at most {max(took):.2f} s | missing: { {w: (len(m), max(m)) for w, m in miss.items()} } | {len(found)} ports | {done.returncode} {done.stderr[:200]}", flush=True)
    return done.stdout
as_plain = ("sudo", "-n", "-u", "plain")
look("netstat", NETSTAT, "/usr/sbin/netstat", "-an"); look("netstat, standard account", NETSTAT, *as_plain, "/usr/sbin/netstat", "-an")
look("nettop", NETTOP, "/usr/bin/nettop", "-L", "1", "-n", "-x", times=150)
print(look("nettop, standard account", NETTOP, *as_plain, "/usr/bin/nettop", "-L", "1", "-n", "-x", times=150)[:1500])
busy = [subprocess.Popen([py, "-c", "while 1: pass"]) for _ in range(8)]
look("nettop, standard account, busy Mac", NETTOP, *as_plain, "/usr/bin/nettop", "-L", "1", "-n", "-x", times=60)
for b in busy: b.kill()
look("nettop without a home", NETTOP, "/usr/bin/env", "-i", "/usr/bin/nettop", "-L", "1", "-n", "-x", times=5)
# the end of a connection does not count
s = socket.create_server(("127.0.0.1", 0)); port = s.getsockname()[1]; c = socket.create_connection(("127.0.0.1", port)); a, _ = s.accept(); s.close()
out = run("/usr/bin/nettop", "-L", "1", "-n", "-x").stdout
print("a connection whose server is gone:", [l for l in out.splitlines() if f":{port}" in l], port in {int(m[1]) for m in NETTOP.finditer(out)})
a.close(); c.recv(1); c.close(); out = run("/usr/bin/nettop", "-L", "1", "-n", "-x").stdout; print("just gone:", [l for l in out.splitlines() if f":{port}" in l])
# a sandbox may not have it
# the names of socket files in netstat
import tempfile
d = tempfile.mkdtemp(dir="/tmp"); u = socket.socket(socket.AF_UNIX); os.chdir(d); u.bind("x\ntcp4 0 0 a.8765 b LISTEN"); u.listen()
print("netstat and a name:", [l for l in run("/usr/sbin/netstat", "-an").stdout.splitlines() if "8765" in l])
