"""A trial, not a part of the app: which ports of this Mac are in use, found by trying to bind each; how long that takes; what the rules make of it."""
import asyncio, errno, os, socket, subprocess, sys, tempfile, time
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_room import fence, verify

def scan(family, kind, only):
    taken, others = [], Counter()
    for port in range(1, 65536):
        with socket.socket(family, kind) as s:
            if family == socket.AF_INET6:
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, only)
            try:
                s.bind(("", port))
            except OSError as e:
                if e.errno == errno.EADDRINUSE:
                    taken.append(port)
                else:
                    others[f"{errno.errorcode.get(e.errno)} up to {port}"] += 1
    return taken, dict(list(others.items())[-3:])

T, U, V4, V6 = socket.SOCK_STREAM, socket.SOCK_DGRAM, socket.AF_INET, socket.AF_INET6
held = {}
def hold(name, family, kind, host, v6only=None, reuse=False):
    s = socket.socket(family, kind)
    if v6only is not None:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, v6only)
    if reuse:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.bind((host, 0))
    if kind == T:
        s.listen()
    held[name] = (s, s.getsockname()[1])
for kind, k in ((T, "tcp"), (U, "udp")):
    hold(f"{k} 127.0.0.1", V4, kind, "127.0.0.1"); hold(f"{k} *4", V4, kind, ""); hold(f"{k} ::1", V6, kind, "::1", 1); hold(f"{k} *6 only", V6, kind, "::", 1); hold(f"{k} *6 both", V6, kind, "::", 0)
    hold(f"{k} 127.0.0.1 reuse", V4, kind, "127.0.0.1", reuse=True); hold(f"{k} ::1 reuse", V6, kind, "::1", 1, True)
root = subprocess.Popen(["sudo", "-n", sys.executable, "-c", "import socket,time\ns=socket.create_server(('127.0.0.1',0));u=socket.socket(type=socket.SOCK_DGRAM);u.bind(('127.0.0.1',0));print(s.getsockname()[1],u.getsockname()[1],flush=True);time.sleep(600)"], stdout=subprocess.PIPE, text=True)
rt, ru = map(int, root.stdout.readline().split())
print(os.uname().release, "sshd on 22, root's:", rt, ru)
found = {}
for name, args in {"tcp 4": (V4, T, 0), "tcp 6 only": (V6, T, 1), "tcp 6 both": (V6, T, 0), "udp 4": (V4, U, 0), "udp 6 only": (V6, U, 1), "udp 6 both": (V6, U, 0)}.items():
    t = time.time(); found[name], odd = scan(*args)
    print(f"{name}: {len(found[name])} in use, {time.time()-t:.2f} s, other errors {odd}")
for kind, r in (("tcp", rt), ("udp", ru)):
    both, two = set(found[f"{kind} 6 both"]), set(found[f"{kind} 4"]) | set(found[f"{kind} 6 only"])
    print(kind, "missed by one scan for both:", [n for n, (_, p) in held.items() if n.startswith(kind) and p not in both], "root's" if r not in both else "", "| missed by two:",
          [n for n, (_, p) in held.items() if n.startswith(kind) and p not in two], "root's" if r not in two else "", "| only in two:", len(two - both), "| 22:", 22 in both, 22 in two)

async def rules():
    home = Path(tempfile.mkdtemp()); ports = sorted(set(found["tcp 6 both"]) | set(found["udp 6 both"]))
    print(len(ports), "ports closed:", ports[:12], "...")
    for n in (1, 50, len(ports), 500, 1000, 2000):
        some = (ports + [p for p in range(20000, 23000) if p not in ports])[:n]
        there = home / str(n); there.mkdir()
        t = time.time()
        try:
            code, tail = await verify.walled("true", {"PATH": os.defpath, "TMPDIR": str(there)}, str(there), 100, some, (str(there),), home / "rules", home)
            print(n, "ports: exit", code, f"{time.time()-t:.2f} s with the knock", tail.kept[-200:])
        except fence.NoFence as e:
            print(n, "ports: ", str(e)[:300], f"{time.time()-t:.2f} s")
        t = time.time()
        subprocess.run([*fence.wall(home / "rules2", fence.rules((there,), fence.servers(*some), fence.tools(home))), "/usr/bin/true"]); print("   start alone", f"{time.time()-t:.2f} s")
    bash = 'for p; do for h in 127.0.0.1 ::1; do (exec 3<>/dev/tcp/$h/$p) 2>&1 | grep -q "Operation not permitted" || echo "$h $p open"; done; done'
    t = time.time(); r = subprocess.run([*fence.wall(home / "rules2", fence.rules((home,), fence.servers(*ports), fence.tools(home))), "/bin/bash", "-c", bash, "bash", *map(str, ports)], capture_output=True, text=True)
    print("bash /dev/tcp:", r.returncode, r.stdout[-300:], r.stderr[-300:], f"{time.time()-t:.2f} s")
    z = 'zmodload zsh/net/tcp || exit 9; for p; do for h in 127.0.0.1 ::1; do e=$({ ztcp $h $p } 2>&1); [[ $e == *"operation not permitted"* ]] || echo "$h $p: $e"; done; done'
    t = time.time(); r = subprocess.run([*fence.wall(home / "rules2", fence.rules((home,), fence.servers(*ports), fence.tools(home))), "/bin/zsh", "-fc", z, "zsh", *map(str, ports)], capture_output=True, text=True)
    print("zsh ztcp:", r.returncode, r.stdout[-300:], r.stderr[-300:], f"{time.time()-t:.2f} s")
asyncio.run(rules())
root.terminate()
