"""A trial: which tools stop at a file that they look for above the project, and what they have to be allowed for that."""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.getcwd())
from agent_room import fence
home = Path(os.path.realpath(Path.home()))
top = home / ".agent-room-worktrees" / "room"
w = Path(tempfile.mkdtemp(dir=(top.mkdir(parents=True, exist_ok=True), top)[1]))
p, h, t = w / "a", w / "h", w / "t"
for d in (p, h, t): d.mkdir()
run = lambda line, cwd=p: subprocess.run(line, shell=True, cwd=cwd, capture_output=True, text=True)
print(os.uname().release, sys.version.split()[0], flush=True)
print(run("npm i -g yarn@1.22.22 2>&1 | tail -2; pip3 --version; brew --version | head -1; which -a uv yarn pnpm bun deno cargo go ruby bundle swift cmake gradle mvn composer php java dotnet").stdout, flush=True)
(p / "package.json").write_text('{"name":"x","version":"1.0.0","private":true,"dependencies":{}}')
print(run("npm install --no-audit --no-fund prettier eslint typescript vitest jest vite webpack webpack-cli @babel/core @babel/cli postcss-cli pnpm@10 yarn@1.22.22 tsx esbuild rollup next react react-dom tailwindcss turbo 2>&1 | tail -3").stdout, flush=True)
print(run(f"{sys.executable} -m venv v; uv pip install -q -p v/bin/python pytest ruff mypy black tox poetry pdm hatch flask django pre-commit isort flake8 pylint coverage setuptools 2>&1 | tail -3").stdout, flush=True)
(p / "a.js").write_text("console.log(1)\n"); (p / "a.ts").write_text("const a: number = 1; console.log(a)\n"); (p / "a.test.js").write_text("test('a', () => {})\n"); (p / "b.spec.mjs").write_text("import {test} from 'vitest'; test('a', () => {})\n")
(p / "test_a.py").write_text("def test_a():\n    pass\n"); (p / "a.py").write_text("print(1)\n")
for name in ("rs", "gomod", "uvp", "rb", "cm", "jv", "sw"): (p / name).mkdir()
(p / "rs/src").mkdir(); (p / "rs/src/main.rs").write_text('fn main(){println!("hi");}\n'); (p / "rs/Cargo.toml").write_text('[package]\nname="x"\nversion="0.1.0"\nedition="2021"\n')
(p / "gomod/go.mod").write_text("module x\n\ngo 1.21\n"); (p / "gomod/main.go").write_text("package main\nfunc main(){println(1)}\n")
(p / "uvp/pyproject.toml").write_text('[project]\nname="x"\nversion="0.1.0"\nrequires-python=">=3.9"\n')
(p / "rb/Gemfile").write_text('source "https://rubygems.org"\n'); (p / "cm/CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.10)\nproject(x C)\nadd_executable(x x.c)\n"); (p / "cm/x.c").write_text("int main(){return 0;}\n")
(p / "sw/Package.swift").write_text('// swift-tools-version:5.5\nimport PackageDescription\nlet package = Package(name: "x", targets: [.executableTarget(name: "x")])\n'); (p / "sw/Sources/x").mkdir(parents=True); (p / "sw/Sources/x/main.swift").write_text("print(1)\n")
run("git init -q; git add package.json; git -c user.name=a -c user.email=a@b commit -qm a")
b = "node_modules/.bin/"
LINES = {
    "errno": f"""{sys.executable} -c '
import os,errno
for f in ("{home}/nothing", "{top}/nothing", "/nothing", "/Users/nothing", "{home}/.ssh/nothing", "{home}/.zshrc", "{home}/.ssh"):
    for how in (os.stat, os.lstat, os.listxattr if hasattr(os, "listxattr") else os.readlink, lambda f: os.open(f, os.O_RDONLY), lambda f: os.access(f, os.R_OK)):
        try: r = how(f); r = r if isinstance(r, bool) else "ok"
        except OSError as e: r = errno.errorcode[e.errno]
        print(r, end=" ")
    print(f)'""",
    "uv venv": "uv venv -q uvenv --clear", "uv sync": "cd uvp && uv sync --offline", "uv run": "cd uvp && uv run --offline python -c 1", "uv pip list": "uv pip list -q -p v/bin/python",
    "yarn 1": b + "yarn --version && " + b + "yarn config list | head -3", "yarn 1 install": f"mkdir -p y1 && cd y1 && echo '{{\"name\":\"y\"}}' > package.json && ../{b}yarn install --offline", "npm": "npm --version && npm ls | head -2 && npm run", "pnpm": b + "pnpm --version && " + b + "pnpm config list | head -3",
    "corepack": "corepack --version", "bun": "bun --version && bun a.ts", "deno": "deno --version && deno run a.ts",
    "node": "node a.js", "tsx": b + "tsx a.ts", "tsc": b + "tsc --noEmit a.ts", "prettier": b + "prettier --check a.js", "eslint": b + "eslint --no-config-lookup a.js", "eslint, looking": b + "eslint a.js; [ $? -lt 3 ]",
    "jest": b + "jest a.test.js", "vitest": b + "vitest run b.spec.mjs", "vite": b + "vite --version; echo '<p>' > index.html; " + b + "vite build", "webpack": b + "webpack --mode production --entry ./a.js -o w", "babel": b + "babel a.js", "postcss": "echo 'a{}' | " + b + "postcss --no-map", "esbuild": b + "esbuild a.ts", "rollup": b + "rollup a.js",
    "next": f"mkdir -p nx/pages && cd nx && ln -sfn ../node_modules node_modules && echo 'export default () => null' > pages/index.js && echo '{{\"name\":\"n\"}}' > package.json && NEXT_TELEMETRY_DISABLED=1 ../{b}next build --webpack", "turbo": b + "turbo --version",
    "pytest": "v/bin/pytest -q test_a.py", "ruff": "v/bin/ruff check a.py", "mypy": "v/bin/mypy a.py", "black": "v/bin/black --check a.py", "isort": "v/bin/isort --check a.py", "flake8": "v/bin/flake8 a.py", "pylint": "v/bin/pylint a.py --disable=all", "coverage": "v/bin/coverage run a.py", "poetry": "cd uvp && ../v/bin/poetry check; ../v/bin/poetry --version", "pdm": "v/bin/pdm --version && cd uvp && ../v/bin/pdm info", "hatch": "v/bin/hatch --version && cd uvp && ../v/bin/hatch version; true", "tox": "v/bin/tox --version; v/bin/tox -l; true", "pre-commit": "v/bin/pre-commit --version",
    "cargo": "cd rs && cargo build --offline", "go": "cd gomod && go build ./... && go vet ./...", "bundle": "cd rb && bundle --version && bundle config list", "ruby": "ruby -e 'puts 1'", "cmake": "cd cm && cmake -B b . && cmake --build b", "make": "cd cm && printf 'a:\\n\\techo 1\\n' > Makefile && make",
    "swift": "cd sw && swift build --disable-sandbox", "gradle": "gradle --version --offline", "mvn": "mvn --version", "java": "java --version", "php": "php -v; composer --version", "dotnet": "dotnet --version", "git": "git status --short && git -C cm log --oneline -1",
}
parents = lambda f: [*Path(f).parents]
near = sorted({str(a) for f in (p, h, t) for a in parents(f)} - {str(w)}, key=len)
child = " ".join(f'(regex #"^{re.escape(a).replace(chr(92) + "-", "-") if a != "/" else ""}/[^/]+$")' for a in near)
NAMES = '(regex #"/(uv\\.toml|\\.yarnrc(\\.yml)?)$")'
kinds = {"now": "", "names": f"(allow file-read-metadata file-test-existence {NAMES})", "exist": f"(allow file-test-existence {child})", "exist, metadata": f"(allow file-test-existence file-read-metadata {child})"}
def one(line, more):
    env = {"PATH": os.environ["PATH"], "LANG": "C.UTF-8", "HOME": str(h), "TMPDIR": str(t), **fence.who(str(t)), "GOFLAGS": "-mod=mod", "GOTOOLCHAIN": "local", "CI": "1"}
    argv = ["/bin/sh", "-c", line] if more is None else [*fence.wall(w / "rules", fence.rules((p, h, t), fence.servers(1) + more + "\n", fence.tools(w / "x"))), "/bin/sh", "-c", line]
    try:
        done = subprocess.run(argv, cwd=p, env=env, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout + done.stderr
    except subprocess.TimeoutExpired as e:
        return "time", ((e.stdout or b"") + (e.stderr or b"")).decode(errors="replace")
for name, line in LINES.items():
    code, said = one(line, None)
    row, texts = [f"out {code}"], []
    if code == 0 or name == "errno":
        last = None
        for kind, more in kinds.items():
            c, s = one(line, more)
            row.append(f"{kind} {c}")
            bad = [l for l in s.splitlines() if re.search("not permitted|EPERM|denied", l, re.I)]
            if name == "errno": bad = s.splitlines()
            if (c or bad) and (bad, c) != last: texts.append((kind, bad[:7] or s.strip().splitlines()[-6:]))
            last = (bad, c)
            if not c and not bad and name != "errno": break
    else:
        texts.append(("outside", said.strip().splitlines()[-2:]))
    print(f"{name} | {' | '.join(row)}", flush=True)
    for kind, lines in texts:
        print(f"    [{kind}] " + "\n        ".join(l[:260] for l in lines), flush=True)
shutil.rmtree(w, ignore_errors=True)
