# Which ports does a deny rule of the sandbox keep closed? Tries many ports, and says what each attempt saw.
import asyncio, collections, os, socket, subprocess, sys, tempfile
from pathlib import Path
import fence

INSIDE = r"""
import socket, sys
def go(port, wait):
    s = socket.socket()
    if wait: s.settimeout(2)
    try:
        s.connect(("127.0.0.1", port)); return "THROUGH"
    except OSError as e: return f"{type(e).__name__}:{e.errno}"
    finally: s.close()
print(" ".join(go(int(p), w) for p in sys.argv[1:] for w in (0, 1)))
"""
BASE = '(allow network-bind (local ip "*:*"))\n(allow network-inbound (local ip "*:*"))\n(allow network-outbound (remote ip "localhost:*"))\n'
DENY = {"three": '(deny network-outbound (remote ip "localhost:{p}") (remote ip "*:{p}") (remote tcp "localhost:{p}"))',
        "four": '(deny network-outbound (remote ip "localhost:{p}") (remote ip "*:{p}") (remote tcp "localhost:{p}") (remote udp "localhost:{p}"))',
        "apart": '(deny network-outbound (remote ip "localhost:{p}"))\n(deny network-outbound (remote ip "*:{p}"))\n(deny network-outbound (remote tcp "localhost:{p}"))\n(deny network-outbound (remote tcp "*:{p}"))',
        "tcp": '(deny network-outbound (remote tcp "*:{p}"))'}
work = Path(tempfile.mkdtemp(dir=Path.home())); (work / "w").mkdir()
seen = {k: collections.Counter() for k in DENY}
bad = {k: [] for k in DENY}
for i in range(60):
    with socket.create_server(("127.0.0.1", 0)) as server:
        p = server.getsockname()[1]
        for kind, deny in DENY.items():
            before = fence.wall(work / "rules", fence.rules((work / "w",), BASE + deny.format(p=p) + "\n", [os.path.realpath(sys.base_prefix)]))
            out = subprocess.run([*before, os.path.realpath(sys.executable), "-I", "-c", INSIDE, str(p)], cwd=work / "w", capture_output=True, text=True, env={"PATH": os.defpath})
            said = out.stdout.strip() or out.stderr.strip()[-200:]
            seen[kind][said] += 1
            if said != "PermissionError:1 PermissionError:1":
                bad[kind].append((p, hex(p), said))
for kind in DENY:
    print(kind, dict(seen[kind])); print("   ", bad[kind][:12])
print("again, the start check itself")
for i in range(15):
    print(asyncio.run(fence.holds(work)), end="; ")
print()
