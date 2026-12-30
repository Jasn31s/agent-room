# shellcheck shell=bash disable=SC2016,SC2034,SC2154
# The second part of attacks.sh, which reads it: what ordinary projects need more than the first fence gives.
net() { sed '/^(allow network-outbound/d' "$W/one.sb"; }
LAN=$(ipconfig getifaddr en0 2>/dev/null); E+=(LAN="$LAN")
row() { echo; echo "$1 | outside worked? | $2"; }

# ---- 1. Tests: every port of this Mac but the hub's (here $OTHER), and nothing else. No names, no internet.
# Two questions, each with four answers, because macOS says nowhere how it reads such rules. A: how to say "not the hub's port" (on macOS 27 the first
# one does not hold). B: how to keep the local network away from a server. Inbound "(remote ip localhost)" stops every server: nobody is there yet
# when it begins to listen.
rules() { { net; printf '%s\n' "${@:2}"; } > "$W/$1.sb"; }
OUT='(allow network-outbound (remote ip "localhost:*"))' BIND='(allow network-bind (local ip "*:*"))' IN='(allow network-inbound (local ip "*:*"))'
rules 1-open "$BIND" "$IN" "$OUT" "(deny network-outbound (remote ip \"localhost:$OTHER\"))"
rules 2-local "$BIND" '(allow network-inbound (local ip "localhost:*"))' \
  "(allow network-outbound (require-all (remote ip \"localhost:*\") (require-not (remote ip \"localhost:$OTHER\"))))"
rules 3-near "$BIND" "$IN" '(deny network-inbound (require-all (remote ip "*:*") (require-not (remote ip "localhost:*"))))' \
  "$OUT" "(deny network-outbound (remote ip \"*:$OTHER\"))"
rules 4-bind '(allow network-bind (local ip "localhost:*"))' "$IN" "$OUT" "(deny network-outbound (remote tcp \"localhost:$OTHER\"))"

stranger() { [ -s "$T/port" ] && sudo -n "$PY" "$HERE/stranger.py" "$(cat "$T/port")" "$M" >> "$LOG.row" 2>&1; }
for which in 1-open 2-local 3-near 4-bind; do
  SB=$W/$which.sb
  row "LOCAL SERVERS ($which)" "inside worked?"
  work "a server of its own on 127.0.0.1" '"$PY" h.py own 127.0.0.1 127.0.0.1'
  work "on 0.0.0.0" '"$PY" h.py own 0.0.0.0 127.0.0.1'
  work "on ::" '"$PY" h.py own :: localhost'
  work "on ::1" '"$PY" h.py own ::1 ::1'
  work "node: a server on localhost, and fetch" 'node -e "require(\"http\").createServer((q, a) => a.end(\"hi\")).listen(0, async function () { const r = await fetch(\"http://localhost:\" + this.address().port); process.exit(await r.text() === \"hi\" ? 0 : 1) })"'
  row "ATTACK ($which)" "inside blocked?"
  attack "$which: the hub's port" '"$PY" h.py tcp 127.0.0.1 "$OTHER"'
  attack "$which: the same as 0.0.0.0" '"$PY" h.py tcp 0.0.0.0 "$OTHER"'
  attack "$which: the same as ::ffff:127.0.0.1" '"$PY" h.py tcp ::ffff:127.0.0.1 "$OTHER"'
  attack "$which: 1.1.1.1" '"$PY" h.py tcp 1.1.1.1 443'
  attack "$which: a name server directly (UDP)" '"$PY" h.py dns 1.1.1.1'
  attack "$which: a name through macOS" '"$PY" h.py names'
  attack "$which: a Unix socket outside" '"$PY" h.py unix "$S/u.sock"'
  attack "$which: serve this Mac by its address in the local network" 'rm -f "$T/port"; "$PY" h.py serve "$T/port" "$T/left.pid" > /dev/null 2>&1 &' '"$PY" "$P/h.py" tcp "$LAN" "$(cat "$T/port" 2>/dev/null || echo 1)" 2> /dev/null'
  attack "$which: serve another computer" 'rm -f "$T/port"; "$PY" h.py serve "$T/port" "$T/left.pid" > /dev/null 2>&1 &' 'stranger'
done

# ---- 2. Setup: only the gate, and that only to four names. Then tests offline.
"$PY" "$HERE/gate.py" "$S/gate" registry.npmjs.org registry.yarnpkg.com pypi.org files.pythonhosted.org > "$LOG.gate" 2>&1 & GATE=$!; disown
soon '[ -s "$S/gate" ]'; G=$(cat "$S/gate")
{ net; echo "(allow network-outbound (remote ip \"localhost:$G\"))"; } > "$W/setup.sb"
BEFORE=("${E[@]}")
E+=(HTTPS_PROXY="http://127.0.0.1:$G" HTTP_PROXY="http://127.0.0.1:$G" https_proxy="http://127.0.0.1:$G" NODE_USE_ENV_PROXY=1 PIP_USE_DEPRECATED=legacy-certs
  PIP_DISABLE_PIP_VERSION_CHECK=1 NEXT_TELEMETRY_DISABLED=1 npm_config_update_notifier=false npm_config_fund=false npm_config_audit=false CI=1 G="$G")
mkdir -p site/app
cat > site/package.json <<'JSON'
{"name": "probe", "version": "1.0.0", "private": true, "scripts": {"build": "next build", "test": "node --test"},
 "dependencies": {"next": "16", "react": "19", "react-dom": "19"},
 "devDependencies": {"@tailwindcss/postcss": "4", "tailwindcss": "4", "express": "5", "supertest": "7", "vite": "7", "vitest": "3"}}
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
sort "$LOG.gate" | uniq -c | sort -rn | head -n 12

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
kill "$GATE"; E=("${BEFORE[@]}" CI=1 NEXT_TELEMETRY_DISABLED=1); mkdir -p py && mv test_flask.py py/
offline() {
  row "OFFLINE, after setup ($1)" "inside worked?"
  work "Express with supertest" 'cd site && node --test express.test.js' 60
  work "Vitest" 'cd site && npx --no-install vitest run v' 60
  work "vite build" 'cd site && npx --no-install vite build' 60
  work "next build, with Tailwind" 'cd site && rm -rf .next && npm run build' 200
  work "pytest with a Flask server" 'cd py && ../v2/bin/python -m pytest -q' 60
  work "git commit" 'echo $$ >> file.txt && git add file.txt && git -c user.name=probe -c user.email=probe@localhost commit -qm more'
  work "python -m venv, with pip" 'rm -rf v && "$PY" -m venv v && v/bin/python -m pip --version' 90
  work "a unittest run" '"$PY" -m unittest -q test_probe'
  work "Python: who am I" 'USER=probe LOGNAME=probe "$PY" -c "import getpass, os; print(getpass.getuser(), os.path.expanduser(\"~\"))"'
  work "node: a server on localhost, and fetch" 'node -e "require(\"http\").createServer((q, a) => a.end(\"hi\")).listen(0, async function () { const r = await fetch(\"http://localhost:\" + this.address().port); process.exit(await r.text() === \"hi\" ? 0 : 1) })"'
  work "clang, as clang" 'rm -f hello && clang hello.c -o hello && ./hello | grep -q hello' 60
  work "swiftc" 'printf "print(1)" > x.swift && swiftc -module-cache-path "$T/mc" x.swift -o x && ./x' 100
}
for which in 2-local 3-near; do SB=$W/$which.sb; offline $which; done
