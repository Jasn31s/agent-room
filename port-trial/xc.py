"""A trial: does a copy of the human's own xcrun_db spare the sandbox the search with xcodebuild?"""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_room import fence
top = Path(os.path.realpath(tempfile.mkdtemp(dir=Path.home()))); own = top / "own"; own.mkdir()
TOOLS = [*fence.tools(top), os.path.realpath(sys.base_prefix)]
def go(line, env):
    text = fence.rules((own,), "", TOOLS); t = time.time()
    done = subprocess.run([*fence.wall(top / "rules", text), "/bin/sh", "-c", line], cwd=own, capture_output=True, text=True, timeout=100, env={"PATH": os.environ["PATH"], "HOME": str(own), "TMPDIR": str(own), **env})
    return f"{time.time() - t:.1f} s | {done.returncode} {(done.stdout + done.stderr).strip()[:300]!r}"
human = Path(os.confstr(65537)) / "xcrun_db"
LINE = "/usr/bin/git --version; /usr/bin/python3 --version; echo 'int main(){}' > a.c; /usr/bin/clang a.c -o a && ./a && echo made; /usr/bin/make --version | head -1; /usr/bin/swift --version 2>&1 | head -1"
print(human, human.exists(), human.exists() and human.stat().st_size)
def with_copy(name):
    db = own / name
    if human.exists(): shutil.copyfile(human, db)
    print(name, "|", go(LINE, {"xcrun_db": str(db)}), "\n   again |", go(LINE, {"xcrun_db": str(db)}))
with_copy("before")
t = time.time(); subprocess.run(LINE.split("; echo")[0], shell=True, capture_output=True, cwd=own); print(f"outside: {time.time() - t:.1f} s", human.exists() and human.stat().st_size)
with_copy("after git and python outside")
subprocess.run(LINE, shell=True, capture_output=True, cwd=own); print("all outside", human.exists() and human.stat().st_size)
with_copy("after all")
print("a fresh one |", go(LINE, {"xcrun_db": str(own / "fresh")}))
if human.exists(): print(human.read_bytes()[:600], subprocess.run(["file", human], capture_output=True, text=True).stdout)
