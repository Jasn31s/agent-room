"""Which words macOS wants for what the sandbox has new. Each line: name | what each form gives."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_room import fence

top = Path(os.path.realpath(tempfile.mkdtemp(dir=Path.home())))
own, other = top / "own", top / "other"
own.mkdir(); other.mkdir()
TOOLS = [*fence.tools(top), os.path.realpath(sys.base_prefix)]
base = fence.RULES.read_text()


def go(line, network="", rules=base, env={}):
    with_ = fence.RULES
    file = top / "changed.sb"; file.write_text(rules)
    fence.RULES = file
    try:
        text = fence.rules((own,), "(net)", TOOLS).replace("(net)", network)
    finally:
        fence.RULES = with_
    done = subprocess.run([*fence.wall(top / "rules", text), "/bin/sh", "-c", line], cwd=own, capture_output=True, text=True, timeout=60,
                          env={"PATH": os.environ["PATH"], "HOME": str(own), "TMPDIR": str(own), **fence.who(own), **env})
    return f"{done.returncode} {(done.stdout + done.stderr).strip()[-260:]!r}"


import time
def show(name, line, env={}, n=1):
    for i in range(n):
        t = time.time(); said = go(line, env=env)
        print(f"{name} #{i} | {time.time() - t:.1f} s | {said}")

GIT = "cd $HOME && /usr/bin/git status --short 2>&1 | cut -c1-130 | head -4; /usr/bin/python3 --version 2>&1 | cut -c1-130 | head -3"
print(subprocess.run("xcode-select -p; ls -l /var/db/xcode_select_link; git init -q %s" % own, shell=True, capture_output=True, text=True).stdout)
show("xcrun_db empty first", GIT, {"xcrun_db": ""}, 2)
show("xcrun_db of its own, fresh", GIT, {"xcrun_db": str(own / "db1")}, 2)
print(os.path.exists(own / "db1"))
show("xcrun_db in an own TMPDIR", GIT, {"xcrun_db": str(own / "db2"), "xcrun_verbose": "1"}, 2)
show("xcrun_nocache", GIT, {"xcrun_db": "", "xcrun_nocache": "1"}, 2)
show("xcrun_db not there to write", GIT, {"xcrun_db": "/nowhere/db"}, 2)
show("xcrun_db of the human's", GIT, {"xcrun_db": subprocess.run("ls -d $(getconf DARWIN_USER_TEMP_DIR)xcrun_db", shell=True, capture_output=True, text=True).stdout.strip()}, 2)
show("clang", "echo 'int main(){}' > a.c; /usr/bin/clang a.c -o a && ./a && echo made", {"xcrun_db": ""}, 2)
show("clang, own", "echo 'int main(){}' > a.c; /usr/bin/clang a.c -o a && ./a && echo made", {"xcrun_db": str(own / "db3")}, 2)
print("etc |", go("ls /opt/homebrew/etc; cat /opt/homebrew/etc/nothere; for f in /opt/homebrew/etc/* /opt/homebrew/etc/my.cnf; do [ -e $f ] && echo there $f; done; cd $HOME; echo x > q; git add q; git status --short; cat /opt/homebrew/etc/openssl@3/openssl.cnf | head -1; head -c 30 /opt/homebrew/etc/openssl@3/openssl.cnf.dist /opt/homebrew/etc/bash_completion.d/brew"))
