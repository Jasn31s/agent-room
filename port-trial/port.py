# Which way to close some ports, and all but this Mac, holds for every port? Many ports, and what must stay open and closed beside them.
import collections, os, platform, random, socket, subprocess, sys, tempfile
from pathlib import Path
import fence

INSIDE = r"""
import json, socket, sys
def go(family, kind, to, data=None):
    s = socket.socket(family, kind); s.settimeout(3)
    try:
        s.sendto(b"x", to) if data else s.connect(to); return "THROUGH"
    except OSError as e: return "closed" if e.errno == 1 else f"{type(e).__name__}:{e.errno}"
    finally: s.close()
I, J, U, T, D = socket.AF_INET, socket.AF_INET6, socket.AF_UNIX, socket.SOCK_STREAM, socket.SOCK_DGRAM
shut, open_, unix, dgram = json.loads(sys.argv[1])
out = {}
for p in shut:
    out.setdefault("shut4 " + go(I, T, ("127.0.0.1", p)), []).append(p); out.setdefault("shut6 " + go(J, T, ("::1", p)), []).append(p)
    out.setdefault("shutmapped " + go(J, T, ("::ffff:127.0.0.1", p)), []).append(p)
    out.setdefault("shutudp " + go(I, D, ("127.0.0.1", p), 1), []).append(p)
for p in open_: out.setdefault("open " + go(I, T, ("127.0.0.1", p)), []).append(p); out.setdefault("open6 " + go(J, T, ("::1", p)), []).append(p)
out["away " + go(I, T, ("192.0.2.1", 443))] = [1]; out["away6 " + go(J, T, ("2001:db8::1", 443))] = [1]; out["awayudp " + go(I, D, ("192.0.2.1", 53), 1)] = [1]
out["real " + go(I, T, ("1.1.1.1", 443))] = [1]
out["unix " + go(U, T, unix)] = [1]; out["unixdgram " + go(U, D, dgram)] = [1]
s = socket.create_server(("127.0.0.1", 0)); out["own " + go(I, T, s.getsockname())] = [1]
print(json.dumps({k: len(v) for k, v in sorted(out.items())}))
"""
SERVE = '(allow network-bind (local ip "*:*"))\n(allow network-inbound (local ip "*:*"))\n'
D4 = '(remote ip "localhost:{p}") (remote ip "*:{p}") (remote tcp "localhost:{p}") (remote udp "localhost:{p}")'
STAR = '(remote ip "localhost:*")'
each = lambda form: lambda ports: "".join(form.replace("{p}", str(p)) + "\n" for p in ports)


def nots(ports, star=STAR, first=True):
    no = " ".join(f'(require-not (remote ip "localhost:{p}")) (require-not (remote ip "*:{p}"))' for p in ports)
    return f"(allow network-outbound (require-all {no if first else star} {star if first else no}))\n"


def every(ports, pool):
    out = set(ports)
    return '(allow network-outbound ' + " ".join(f'(remote ip "localhost:{p}")' for p in pool if p not in out) + ")\n"


FORMS = {
    "not these, then any": nots,
    "not (any of these), then any": lambda ports: "(allow network-outbound (require-all (require-not (require-any " + " ".join(D4.replace("{p}", str(p)) for p in ports) + f")) {STAR}))\n",
    "star tcp, deny ip": lambda ports: '(allow network-outbound (remote tcp "localhost:*") (remote udp "localhost:*"))\n' + each('(deny network-outbound (remote ip "localhost:{p}"))')(ports),
    "star ip, deny tcp udp": lambda ports: f"(allow network-outbound {STAR})\n" + each('(deny network-outbound (remote tcp "localhost:{p}") (remote udp "localhost:{p}"))')(ports),
    "star tcp4, deny ip": lambda ports: '(allow network-outbound (remote tcp4 "localhost:*"))\n' + each('(deny network-outbound (remote ip "localhost:{p}"))')(ports),
    "deny with domain": lambda ports: f"(allow network-outbound {STAR})\n" + each('(deny network-outbound (require-all (socket-domain AF_INET) (remote ip "localhost:{p}")) (require-all (socket-domain AF_INET6) (remote ip "localhost:{p}")))')(ports),
    "allow with domain": lambda ports: f"(allow network-outbound (require-all (socket-domain AF_INET) {STAR}) (require-all (socket-domain AF_INET6) {STAR}))\n" + each("(deny network-outbound " + D4 + ")")(ports),
    "deny no-log": lambda ports: f"(allow network-outbound {STAR})\n" + each("(deny network-outbound (with no-log) " + D4 + ")")(ports),
    "deny signal": lambda ports: f"(allow network-outbound {STAR})\n" + each("(deny network-outbound (with send-signal SIGKILL) " + D4 + ")")(ports),
    "deny network*": lambda ports: f"(allow network-outbound {STAR})\n" + each("(deny network* " + D4 + ")")(ports),
    "every one of 2000": lambda ports: every(ports, FEW),
    "every one of 16384": lambda ports: every(ports, range(49152, 65536)),
    "every one of 30000": lambda ports: every(ports, range(35536, 65536)),
    "every one of 64512": lambda ports: every(ports, range(1024, 65536)),
}
FEW = range(49152, 51152)
work = Path(os.path.realpath(tempfile.mkdtemp(dir=Path.home()))); (work / "w").mkdir()
PY = os.path.realpath(sys.executable)
base = [os.path.realpath(sys.base_prefix), "/Library/Developer"]
import json
print(platform.mac_ver()[0], platform.machine(), sys.version.split()[0], flush=True)
os.chdir(work)
unix = socket.socket(socket.AF_UNIX); unix.bind("u"); unix.listen()
dgram = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM); dgram.bind("d")


def servers(n):
    out = []
    while len(out) < n:
        s = socket.socket(socket.AF_INET6); s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try: s.bind(("::", random.choice((0, random.randint(1024, 65535))))); s.listen(); out.append(s)
        except OSError: s.close()
    return out


import time
for form, text in FORMS.items():
    for many in (3, 20) if not form.startswith("every") else (3,):
        total = collections.Counter(); said = ""; took = 0
        for _ in range({3: 10, 20: 2}[many] if not form.startswith("every") else 3):
            shut, free = servers(many), servers(2)
            ports = [[s.getsockname()[1] for s in x] for x in (shut, free)]
            before = fence.wall(work / "rules", fence.rules((work / "w",), SERVE + text((*ports[0], 53)), base))
            at = time.time()
            try:
                r = subprocess.run([*before, PY, "-I", "-c", INSIDE, json.dumps([*ports, str(work / "u"), str(work / "d")])], cwd=work / "w", capture_output=True, text=True, env={"PATH": os.defpath}, timeout=25)
                took = time.time() - at
                total.update(json.loads(r.stdout))
            except subprocess.TimeoutExpired: said = "too slow"
            except ValueError: said = (r.stdout + r.stderr)[-300:]
            for s in (*shut, *free): s.close()
        print(f"{form} | {many} ports | {took:.2f} s |", dict(sorted(total.items())), said, flush=True)
