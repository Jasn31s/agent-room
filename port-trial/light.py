"""A trial: lighter ways to learn which ports are in use, and how much a full scan costs macOS."""
import errno, os, re, socket, subprocess, sys, time
T, U, V4, V6 = socket.SOCK_STREAM, socket.SOCK_DGRAM, socket.AF_INET, socket.AF_INET6
held = {}
def hold(name, family, kind, host, v6only=None):
    s = socket.socket(family, kind)
    if v6only is not None:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, v6only)
    s.bind((host, 0))
    if kind == T:
        s.listen()
    held[name] = (s, s.getsockname()[1])
for kind, k in ((T, "tcp"), (U, "udp")):
    hold(f"{k} 127.0.0.1", V4, kind, "127.0.0.1"); hold(f"{k} *4", V4, kind, ""); hold(f"{k} ::1", V6, kind, "::1", 1); hold(f"{k} *6 only", V6, kind, "::", 1); hold(f"{k} *6 both", V6, kind, "::", 0)
other = subprocess.Popen([sys.executable, "-c", "import socket,time\ns=socket.create_server(('127.0.0.1',0));u=socket.socket(type=socket.SOCK_DGRAM);u.bind(('127.0.0.1',0));print(s.getsockname()[1],u.getsockname()[1],flush=True);time.sleep(600)"], stdout=subprocess.PIPE, text=True)
root = subprocess.Popen(["sudo", "-n", sys.executable, "-c", "import socket,time\ns=socket.create_server(('127.0.0.1',0));u=socket.socket(type=socket.SOCK_DGRAM);u.bind(('127.0.0.1',0));print(s.getsockname()[1],u.getsockname()[1],flush=True);time.sleep(600)"], stdout=subprocess.PIPE, text=True)
want = {name: port for name, (_, port) in held.items()}
want["another program tcp"], want["another program udp"] = map(int, other.stdout.readline().split())
want["root's tcp"], want["root's udp"] = map(int, root.stdout.readline().split())
print(os.uname().release, flush=True)
def show(name, *argv):
    t = time.time()
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
    except Exception as e:
        return print(name, "|", type(e).__name__)
    ports = {int(p) for p in re.findall(r"[:.](\d+)\b", done.stdout)}
    print(f"{name} | {time.time() - t:.2f} s | {len(done.stdout.splitlines())} lines | missing: {[n for n, p in want.items() if p not in ports]} | {done.stderr.strip()[:200]}", flush=True)
    return done.stdout
show("netstat -an", "/usr/sbin/netstat", "-an")
show("netstat -anv", "/usr/sbin/netstat", "-anv")
print((show("lsof", "/usr/sbin/lsof", "-nP", "-i") or "")[:1500])
show("lsof as root", "sudo", "-n", "/usr/sbin/lsof", "-nP", "-i")
show("lsof -F", "/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-iUDP", "-FPn")
print((show("nettop", "/usr/bin/nettop", "-L", "1", "-n", "-x") or "")[:1200])
show("sysctl names", "/bin/sh", "-c", "sysctl -a 2>/dev/null | grep -iE 'maxsock|pcbcount|somaxconn|nmbclust|portrange|zone_map|statistics'")
def limits():
    print("  ", subprocess.run("sysctl kern.ipc.maxsockets kern.num_files net.inet.tcp.pcbcount net.inet.udp.pcbcount kern.ipc.numopensockets kern.maxfiles 2>/dev/null | tr '\\n' ' '; netstat -m 2>/dev/null | head -4 | tr '\\n' ' '", shell=True, capture_output=True, text=True).stdout, flush=True)
limits()
def scan(family, kind, pause=0, every=0):
    taken, full, first = [], 0, None
    for port in range(1, 65536):
        if every and port % every == 0:
            time.sleep(pause)
        while True:
            try:
                s = socket.socket(family, kind)
                break
            except OSError as e:
                if e.errno != errno.ENOBUFS:
                    raise
                full += 1; first = first or port; time.sleep(0.05)
        with s:
            if family == V6:
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            try:
                s.bind(("", port))
            except OSError as e:
                if e.errno != errno.EADDRINUSE:
                    print("   ", errno.errorcode.get(e.errno), port)
                taken.append(port)
    return taken, full, first
for round in range(3):
    for name, args in {"tcp4": (V4, T), "tcp6": (V6, T), "udp4": (V4, U), "udp6": (V6, U)}.items():
        t = time.time(); taken, full, first = scan(*args)
        print(f"scan {round} {name}: {len(taken)} in use, {time.time() - t:.2f} s, no buffers {full} times, first at {first}", flush=True)
        limits()
t = time.time()
while time.time() - t < 20:
    try:
        socket.socket().close(); break
    except OSError as e:
        print("another program would see", e); time.sleep(1)
time.sleep(10); limits()
print("---- who holds a port after its server is gone")
def had(port, family=V4, host="", reuse=False):
    with socket.socket(family, T) as s:
        if reuse: s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == V6: s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        try: s.bind((host, port)); return "free"
        except OSError as e: return errno.errorcode[e.errno]
def look(name, port):
    print(name, {f"{h or '*'}{' reuse' if r else ''}": had(port, f, h, r) for f, h in ((V4, ""), (V4, "127.0.0.1"), (V6, "::"), (V6, "::1")) for r in (False, True)}, flush=True)
gone = socket.create_server(("127.0.0.1", 0)); port = gone.getsockname()[1]
c = socket.create_connection(("127.0.0.1", port)); a, _ = gone.accept(); a.close(); c.recv(1); c.close(); gone.close()
look("just gone", port)
for f, h in ((V4, "127.0.0.1"), (V4, ""), (V6, "::1"), (V6, "::")):
    s = socket.socket(f, T); s.bind((h, 0)); s.listen(); look(f"listens on {h or '*'}", s.getsockname()[1])
    s = socket.socket(f, T); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind((h, 0)); s.listen(); look(f"listens on {h or '*'}, reuse", s.getsockname()[1])
out = socket.create_connection(("github.com", 443)); look("an end of a connection to github.com", out.getsockname()[1])
