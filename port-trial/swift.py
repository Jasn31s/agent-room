"""A trial: what `swift build` wants to see of /tmp."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.getcwd())
from agent_room import fence
top = Path(tempfile.mkdtemp(dir=os.path.realpath(Path.home()))); p, t = top / "p", top / "t"; (p / "Sources/x").mkdir(parents=True); t.mkdir()
(p / "Package.swift").write_text('// swift-tools-version:5.5\nimport PackageDescription\nlet package = Package(name: "x", targets: [.executableTarget(name: "x")])\n'); (p / "Sources/x/main.swift").write_text("print(1)\n")
for name, more in {"now": "", "tmp": '(allow file-read-metadata file-test-existence (literal "/private/tmp"))'}.items():
    d = subprocess.run([*fence.wall(top / "rules", fence.rules((p, t), more + "\n", fence.tools(top))), "/bin/sh", "-c", "rm -rf .build; swift build --disable-sandbox && .build/debug/x"], cwd=p, capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(t), "TMPDIR": str(t), **fence.who(str(t))})
    print(name, d.returncode, (d.stdout + d.stderr)[-700:], flush=True)
