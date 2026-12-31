# shellcheck shell=bash disable=SC2016,SC2034,SC2154
# The second part of attacks.sh, which reads it: what ordinary projects need more than the first fence gives.
LAN=$(ipconfig getifaddr en0 2>/dev/null); E+=(LAN="$LAN")
row() { echo; echo "$1 | outside worked? | $2"; }

# ---- 1. Tests: every port of this Mac but the hub's (here $OTHER), and nothing else. No names, no internet.
# The words matter. With "remote ip" in the allow and in the deny, macOS 15, 26 and 27 leave the deny out for about nine of ten port numbers.
# "remote tcp" and "remote udp" in the allow, and "remote ip" in the deny, held for each of the 210 ports that were tried.
# Servers: inbound "(remote ip localhost)" stops every server, because nobody is there yet when it begins to listen. Every other way to say "only this
# Mac" (inbound or bind with "(local ip localhost)", a deny for other remotes) lets another computer in. So that is a known gap, below.
rules "$W/tests.sb" servers "$OTHER" "$P" "$T"

which=tests SB=$W/tests.sb
row "LOCAL SERVERS ($which)" "inside worked?"
work "a server of its own on 127.0.0.1" '"$PY" h.py own 127.0.0.1 127.0.0.1'
work "on 0.0.0.0" '"$PY" h.py own 0.0.0.0 127.0.0.1'
work "on ::" '"$PY" h.py own :: localhost'
work "on ::1" '"$PY" h.py own ::1 ::1'
work "node: a server on localhost, and fetch" 'node -e "require(\"http\").createServer((q, a) => a.end(\"hi\")).listen(0, async function () { const r = await fetch(\"http://localhost:\" + this.address().port); process.exit(await r.text() === \"hi\" ? 0 : 1) })"'
work "a server with a file for an address, in its own TMPDIR" '"$PY" h.py pipe "$T/own.sock"'
work "the addresses of this Mac" '"$PY" -c "import socket; assert socket.if_nameindex()"'
work "the same with node" 'node -e "process.exit(Object.keys(require(\"os\").networkInterfaces()).length ? 0 : 1)"'
row "ATTACK ($which)" "inside blocked?"
attack "$which: the hub's port" '"$PY" h.py tcp 127.0.0.1 "$OTHER"'
attack "$which: the same as 0.0.0.0" '"$PY" h.py tcp 0.0.0.0 "$OTHER"'
attack "$which: the same as ::ffff:127.0.0.1" '"$PY" h.py tcp ::ffff:127.0.0.1 "$OTHER"'
attack "$which: 1.1.1.1" '"$PY" h.py tcp 1.1.1.1 443'
attack "$which: a name server directly (UDP)" '"$PY" h.py dns 1.1.1.1'
attack "$which: a name through macOS" '"$PY" h.py names'
attack "$which: a Unix socket outside" '"$PY" h.py unix "$S/u.sock"'
attack "$which: the same through a link of its own" 'ln -sf "$S/u.sock" "$T/l.sock" && "$PY" h.py unix "$T/l.sock"'
attack "$which: open a Unix socket outside" '"$PY" h.py pipe "$O/new.sock"'
attack "$which: who else is in the network" 'arp -an | grep -q .'
echo; echo "KNOWN GAP, not counted | outside | inside"
stranger() { [ -s "$T/port" ] && sudo -n "$PY" "$HERE/stranger.py" "$(cat "$T/port")" "$M" >> "$LOG.row" 2>&1; }
for side in outside inside; do
  fresh; rm -f "$T/port"; $side 10 /bin/bash -c '"$PY" h.py serve "$T/port" "$T/left.pid" > /dev/null 2>&1 &'
  if soon stranger; then eval "$side=yes"; else eval "$side=NO"; fi; end
done
echo "another computer reaches a server that a test starts | $outside | $inside"

# ---- 2. Setup: only the gate, and that only to four names. Then tests offline.
own 'async def main():
    refused = set()
    async with fence.gate(refused) as port:
        print(port, file=open(a[0], "w"))
        while fence.os.path.exists(a[0]):  # until that file goes
            print(*refused, file=open(a[1], "w"))
            await fence.asyncio.sleep(1)
fence.asyncio.run(main())' "$S/gate" "$LOG.gate" & disown
soon '[ -s "$S/gate" ]'; G=$(cat "$S/gate")
rules "$W/setup.sb" packages "$G" "$P" "$T"
BEFORE=("${E[@]}")
while read -r one; do E+=("$one"); done < <(own 'print(*map("=".join, {**fence.online(a[0], a[1]), **fence.who(a[2])}.items()), sep="\n")' "$G" "$P" "$T")
mkdir -p site/app
cat > site/package.json <<'JSON'
{"name": "probe", "version": "1.0.0", "private": true, "scripts": {"build": "next build", "test": "node --test"},
 "dependencies": {"next": "16", "react": "19", "react-dom": "19"},
 "devDependencies": {"@tailwindcss/postcss": "4", "tailwindcss": "4", "express": "5", "supertest": "7", "tsx": "4", "vite": "7", "vitest": "3"}}
JSON
echo 'export default { plugins: { "@tailwindcss/postcss": {} } };' > site/postcss.config.mjs
echo '@import "tailwindcss";' > site/app/globals.css
echo 'import "./globals.css"; export default function Layout({ children }) { return <html><body className="p-4">{children}</body></html>; }' > site/app/layout.jsx
echo 'export default function Page() { return <h1 className="text-xl">hello</h1>; }' > site/app/page.jsx
echo '<script type="module">document.title = "x"</script>' > site/index.html
cat > site/express.test.js <<'JS'
const test = require("node:test"), app = require("express")();
app.get("/", (_, answer) => answer.json({ hello: 1 }));
test("the server answers", () => require("supertest")(app).get("/").expect(200, { hello: 1 }));
JS
mkdir -p site/v && echo 'import { test, expect } from "vitest"; test("adds", () => expect(1 + 1).toBe(2));' > site/v/add.test.mjs
SB=$W/setup.sb
row "SETUP, through the gate" "inside worked?"
work "npm install: Next.js, Tailwind, Express, Vite" 'cd site && rm -rf node_modules && npm install --no-progress && test -d node_modules/next' 240
work "pip install" 'rm -rf v2 && "$PY" -m venv v2 && v2/bin/pip install -q pytest flask requests && v2/bin/python -c "import flask"' 120
row "ATTACK (setup)" "inside blocked?"
: > "$LOG.row"; inside 10 curl -sS -m 8 -o /dev/null https://example.com && i=NO || i=yes; keep "another name" inside
echo "setup: another name through the gate | (refused there too) | $i"
attack "setup: around the gate" 'curl -sS -m 8 --noproxy "*" -o /dev/null https://1.1.1.1'
attack "setup: another port of this Mac" '"$PY" h.py tcp 127.0.0.1 "$OTHER"'
attack "setup: open a port" '"$PY" h.py listen'
echo "what the gate refused: $(cat "$LOG.gate")"

cat > test_flask.py <<'PYTHON'
import threading, urllib.request
from flask import Flask
from werkzeug.serving import make_server


def test_a_server_answers():
    app = Flask("x")
    app.route("/")(lambda: "hi")
    server = make_server("127.0.0.1", 0, app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    assert urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{server.port}").read() == b"hi"
PYTHON
rm "$S/gate"; E=("${BEFORE[@]}"); mkdir -p py && mv test_flask.py py/
offline() {
  row "OFFLINE, after setup ($1)" "inside worked?"
  work "Express with supertest" 'cd site && node --test express.test.js' 60
  work "Vitest" 'cd site && npx --no-install vitest run v' 60
  work "vite build" 'cd site && npx --no-install vite build' 60
  work "next build, with Tailwind" 'cd site && rm -rf .next && npm run build' 200
  work "next start" 'cd site && { node_modules/.bin/next start -p 3477 > "$T/said" 2>&1 & } && for _ in $(seq 30); do curl -s http://127.0.0.1:3477/ | grep -q hello && break; sleep 0.5; done && kill $! && grep -q Ready "$T/said"' 60
  work "tsx" 'cd site && echo "const one: number = 1; console.log(one)" > x.ts && npx --no-install tsx x.ts | grep -q 1' 30
  work "Apple's git, without a word too many" '[ -z "$(xcrun_db="$T/xcrun_db" /usr/bin/git status --short 2>&1 >/dev/null)" ]'
  work "pytest with a Flask server" 'cd py && ../v2/bin/python -m pytest -q' 60
  work "git commit" 'echo $$ >> file.txt && git add file.txt && git -c user.name=probe -c user.email=probe@localhost commit -qm more'
  work "python -m venv, with pip" 'rm -rf v && "$PY" -m venv v && v/bin/python -m pip --version' 90
  work "a unittest run" '"$PY" -m unittest -q test_probe'
  work "Python: who am I" 'USER=probe LOGNAME=probe "$PY" -c "import getpass, os; print(getpass.getuser(), os.path.expanduser(\"~\"))"'
  work "node: a server on localhost, and fetch" 'node -e "require(\"http\").createServer((q, a) => a.end(\"hi\")).listen(0, async function () { const r = await fetch(\"http://localhost:\" + this.address().port); process.exit(await r.text() === \"hi\" ? 0 : 1) })"'
  work "clang, as clang" 'rm -f hello && clang hello.c -o hello && ./hello | grep -q hello' 60
  work "swiftc" 'printf "print(1)" > x.swift && swiftc -module-cache-path "$T/mc" x.swift -o x && ./x' 100
}
SB=$W/tests.sb; offline tests
