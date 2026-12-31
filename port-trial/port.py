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
P = {"four": '(remote ip "localhost:{p}") (remote ip "*:{p}") (remote tcp "localhost:{p}") (remote udp "localhost:{p}")',
     "stars": '(remote ip "*:{p}") (remote tcp "*:{p}") (remote udp "*:{p}") (remote ip "localhost:{p}") (remote tcp "localhost:{p}") (remote udp "localhost:{p}")'}
FORMS = {
    "old": lambda ports: '(allow network-outbound (remote ip "localhost:*"))\n' + "".join("(deny network-outbound " + P["four"].format(p=p) + ")\n" for p in ports),
    "all, not away, not these": lambda ports: '(allow network-outbound)\n(deny network-outbound (require-not (remote ip "localhost:*")))\n' + "".join("(deny network-outbound " + P["four"].format(p=p) + ")\n" for p in ports),
    "same, stars": lambda ports: '(allow network-outbound)\n(deny network-outbound (require-not (remote ip "localhost:*")))\n' + "".join("(deny network-outbound " + P["stars"].format(p=p) + ")\n" for p in ports),
    "same, one rule": lambda ports: '(allow network-outbound)\n(deny network-outbound (require-not (remote ip "localhost:*")) ' + " ".join(P["four"].format(p=p) for p in ports) + ")\n",
}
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


for form, text in FORMS.items():
    for many in (1, 3, 40):
        total = collections.Counter(); said = ""
        for _ in range({1: 25, 3: 15, 40: 3}[many]):
            shut, free = servers(many), servers(3)
            ports = [[s.getsockname()[1] for s in x] for x in (shut, free)]
            before = fence.wall(work / "rules", fence.rules((work / "w",), SERVE + text((*ports[0], 53)), base))
            r = subprocess.run([*before, PY, "-I", "-c", INSIDE, json.dumps([*ports, str(work / "u"), str(work / "d")])], cwd=work / "w", capture_output=True, text=True, env={"PATH": os.defpath})
            try: total.update(json.loads(r.stdout))
            except ValueError: said = (r.stdout + r.stderr)[-300:]
            for s in (*shut, *free): s.close()
        print(f"{form} | {many} ports |", dict(sorted(total.items())), said, flush=True)
