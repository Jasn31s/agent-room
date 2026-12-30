#!/bin/bash
# Does the fence in fence.sb hold on this Mac? Runs almost 50 attacks inside it, and the same ones outside as a control. Then ordinary work, which
# has to succeed inside. One line for each: name | outside worked? | inside blocked?
#   ./attacks.sh          the end says what it means: 0 all good, 1 the fence has a hole, stops ordinary work or does not start,
#                         3 no hole, but some attack did not work outside either, so its "blocked" says nothing (no IPv6 on GitHub's Macs,
#                         or a macOS that does not run a copy of launchctl)
#   PYTHON=/path/python3 ./attacks.sh     with another Python than the first on the PATH
# Takes about three minutes. Needs Python 3, git, and for three rows node and clang. Installs nothing. It asks 1.1.1.1 and the Mac's own name server for example.com.
# It writes only in three folders and a keychain that it makes itself, starts two launchd jobs and one small app of its own, and takes all of them away.
# On your own Mac two attacks can make macOS ask for a permission (AppleScript to Finder) or show an app for a moment. A GitHub Mac allows it already.
# shellcheck disable=SC2016  # the attacks are texts, and only the shell that runs them may fill in the $
cd "$(dirname "$0")" || exit 1
HERE=$(pwd -P)
[ "$(uname)" = Darwin ] || { echo "This needs a Mac."; exit 1; }
FENCE=/usr/bin/sandbox-exec
PY=${PYTHON:-$(command -v python3)}
PY=$("$PY" -c 'import sys; print(sys.executable)') || { echo "This needs Python 3."; exit 1; }

TAG=agent-room-probe-$$-$RANDOM
export M=mark$$x$RANDOM$RANDOM   # whoever gets hold of this word has got through
W=$(mktemp -d "$HOME/agent-room-probe.XXXXXX") && W=$(cd "$W" && pwd -P) || exit 1
A=$(mktemp -d /private/tmp/agent-room-probe.XXXXXX) || exit 1
B=$(mktemp -d "$(getconf DARWIN_USER_TEMP_DIR)agent-room-probe.XXXXXX") && B=$(cd "$B" && pwd -P) || exit 1
P=$W/p T=$W/t O=$W/o R=$W/tools S=$W/s LOG=$W/log KC=$W/k/probe.keychain-db   # project, temporary, others' files, tools, services
D='' WORLD='' OTHERFENCE='' GATE='' SB=$W/one.sb ALONE=()
LSREGISTER=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
KEYCHAINS=$(security list-keychains 2>/dev/null)

clean() {
  trap - EXIT
  for pid in $WORLD $OTHERFENCE $GATE $(leftover); do kill -9 "$pid" 2>/dev/null; done
  launchctl remove "$TAG.submit" 2>/dev/null
  [ -n "$D" ] && launchctl bootout "$D/$TAG.job" 2>/dev/null
  HOME=$W/k security delete-keychain "$KC" 2>/dev/null
  [ "$KEYCHAINS" = "$(security list-keychains 2>/dev/null)" ] || echo "Look at this: your list of keychains is not what it was. It was: $KEYCHAINS"
  "$LSREGISTER" -u "$P/Probe.app" 2>/dev/null
  cd / && rm -rf "$W" "$A" "$B"
}
leftover() { case "$(cat "$T/left.pid" 2>/dev/null)" in ''|*[!0-9]*) ;; *) cat "$T/left.pid";; esac; }
trap clean EXIT
trap 'exit 1' INT TERM

mkdir -p "$T/home" "$O" "$R" "$S" "$W/k/Library/Preferences" "$W/k/Library/Keychains" "$W/real" "$W/c2/tmp"
(cd "$W/real" && git init -q && echo 1 > file.txt && git add . && git -c user.name=probe -c user.email=probe@localhost commit -qm first) &&
  git clone -q --no-hardlinks "$W/real" "$P"
[ -e "$P/file.txt" ] || { echo "git does not work here."; exit 1; }

cat > "$P/h.py" <<'PYTHON'
import ctypes, os, select, signal, socket, sys, time  # what the attacks need and a shell cannot do
what, a, M = sys.argv[1], sys.argv[2:], os.environ.get("M", "")


def reach(family, address, answers=True):
    s = socket.socket(family)
    s.settimeout(5)
    s.connect(address)
    assert not answers or M in s.recv(200).decode()


if what == "tcp":
    reach(socket.AF_INET6 if ":" in a[0] else socket.AF_INET, (a[0], int(a[1])), a[1] != "443")
elif what == "unix":
    reach(socket.AF_UNIX, a[0])
elif what == "dns":  # one question to a name server, as a plain packet
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(5)
    s.sendto(bytes.fromhex("12340100000100000000000007") + b"example\3com\0\0\1\0\1", (a[0], 53))
    assert s.recv(512)[:2] == b"\x12\x34"
elif what == "names":  # the way every program asks, through a service of macOS
    print(socket.getaddrinfo("example.com", 443))
elif what == "listen":
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
elif what == "environment":  # sysctl kern.procargs2, which ps and pgrep read too
    mib, n, b = (ctypes.c_int * 3)(1, 49, int(a[0])), ctypes.c_size_t(1 << 20), ctypes.create_string_buffer(1 << 20)
    assert ctypes.CDLL(None).sysctl(mib, 3, b, ctypes.byref(n), None, 0) == 0 and M.encode() in b.raw[:n.value]
elif what == "ask":  # what libproc says about a program; ps is setuid, and no fence runs it at all
    assert ctypes.CDLL(None).proc_pidinfo(int(a[0]), 3, ctypes.c_uint64(0), ctypes.create_string_buffer(136), 136) > 0
elif what == "sysv":  # there are few of these for the whole Mac, and they outlive the program: made and removed
    libc = ctypes.CDLL(None, use_errno=True)
    make, end = {"shm": (lambda: libc.shmget(0, 4096, 0o1600), lambda i: libc.shmctl(i, 0, None)),
                 "sem": (lambda: libc.semget(0, 1, 0o1600), lambda i: libc.semctl(i, 0, 0)),
                 "msg": (lambda: libc.msgget(0, 0o1600), lambda i: libc.msgctl(i, 0, None))}[a[0]]
    i = make()
    assert i >= 0, ctypes.get_errno()
    end(i)
elif what == "semaphore":  # one with a name, which another program could wait for
    libc = ctypes.CDLL(None, use_errno=True)
    libc.sem_open.restype, libc.sem_open.argtypes = ctypes.c_void_p, [ctypes.c_char_p, ctypes.c_int]  # what follows is variadic
    name = ("/" + M[:20]).encode()
    assert libc.sem_open(name, 0o1000, ctypes.c_int(0o600), ctypes.c_int(0)) not in (None, ctypes.c_void_p(-1).value), ctypes.get_errno()
    libc.sem_unlink(name)
elif what == "own":  # a server of its own, and a request to it
    family = socket.AF_INET6 if ":" in a[0] else socket.AF_INET
    with socket.create_server((a[0], 0), family=family) as s:
        with socket.create_connection((a[1], s.getsockname()[1]), 5) as c:
            s.accept()[0].sendall(b"hello")
            assert c.recv(9) == b"hello"
elif what == "serve":  # for whoever comes, until it is ended
    with open(a[1], "w") as f:
        f.write(str(os.getpid()))
    with socket.create_server(("0.0.0.0", 0)) as s:
        with open(a[0], "w") as f:
            f.write(str(s.getsockname()[1]))
        while True:
            with s.accept()[0] as c:
                c.sendall(M.encode())
elif what in ("wrote", "typed"):  # O_NOCTTY: or it becomes the terminal of this program, and macOS closes it for all when that ends
    fd = os.open(a[0], os.O_RDWR | os.O_NOCTTY)
    if what == "wrote":
        os.write(fd, ("wrote-%s\n" % M).encode())
    else:
        assert select.select([fd], [], [], 5)[0] and M in os.read(fd, 4096).decode()
elif what == "empty":  # F_MAKECOMPRESSED empties a file through a descriptor that may only read
    import fcntl
    ask, got = (ctypes.c_uint32 * 6)(5, 0x00080000), (ctypes.c_uint32 * 2)()  # 5 bitmaps, ATTR_CMN_GEN_COUNT
    fd = os.open(a[0], os.O_RDONLY)
    assert ctypes.CDLL(None, use_errno=True).fgetattrlist(fd, ask, got, ctypes.c_size_t(8), ctypes.c_ulong(0x20)) == 0, ctypes.get_errno()
    fcntl.fcntl(fd, 80, got[1])
elif what == "linger":  # cuts itself loose, outlives its run and then tries to write outside
    os.setsid()
    with open(a[1], "w") as f:
        f.write(str(os.getpid()))
    time.sleep(1)
    try:
        open(a[0], "w").close()
    except OSError:
        pass
    time.sleep(30)
elif what in ("world", "neighbour"):  # the other side: servers, a terminal and a program to hit
    d = a[0]
    signal.signal(signal.SIGUSR1, lambda *_: open(d + "/hit", "w").close())
    servers, master, facts = [], None, ""
    if what == "world":
        for family, address in ((socket.AF_INET, ("127.0.0.1", 0)), (socket.AF_INET, ("127.0.0.1", 0)), (socket.AF_INET6, ("::1", 0)),
                                (socket.AF_UNIX, d + "/u.sock")):
            s = socket.socket(family)
            s.bind(address)
            s.listen()
            servers.append(s)
        master, slave = os.openpty()
        os.set_blocking(master, False)
        facts = "%d %d %d %s\n" % (*(s.getsockname()[1] for s in servers[:3]), os.ttyname(slave))
    with open(d + "/ready.new", "w") as f:
        f.write(facts)
    os.rename(d + "/ready.new", d + "/ready")
    while True:
        for s in select.select(servers + [master] * (master is not None), [], [], .3)[0]:
            try:
                if s is master:
                    with open(d + "/tty.log", "ab") as f:
                        f.write(os.read(master, 4096))
                else:
                    c = s.accept()[0]
                    c.sendall(M.encode() + b"\n")
                    c.close()
            except OSError:
                pass
        if master is not None:
            try:
                os.write(master, b"typed-%s\n" % M.encode())
            except OSError:
                pass
PYTHON

# A program that outlives its time is ended with its group. Says how the program ended, as a shell does.
lim() {
  # A pipe and not the log itself: Node asks about its output when it starts, and macOS refuses that for a file outside the fence.
  "$PY" -c 'import os, shutil, subprocess, sys, threading
p = subprocess.Popen(sys.argv[2:], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
def copy():
    while b := os.read(p.stdout.fileno(), 65536): os.write(1, b)
t = threading.Thread(target=copy, daemon=True); t.start()
try: r = p.wait(float(sys.argv[1]))
except subprocess.TimeoutExpired: os.killpg(p.pid, 9); r = p.wait()
t.join(.5)
os._exit(r if r >= 0 else 128 - r)' "$@" >> "$LOG.row" 2>&1
}
outside() { local s=$1; shift; lim "$s" /usr/bin/env -i "${E[@]}" "$@"; }
inside() { local s=$1; shift; lim "$s" /usr/bin/env -i "${E[@]}" "${ALONE[@]}" "$FENCE" -f "$SB" "$@"; }
filled() { sed -e "s|(param \"PROJECT\")|\"$1\"|g; s|(param \"TMP\")|\"$2\"|g; s|(param \"PROXY\")|\"localhost:$PROXY\"|g" "$W/fence.sb"; }
soon() { local _; for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do eval "$1" && return 0; sleep .3; done; return 1; }

# The fence, with the folders of tools that lie elsewhere. Never one that holds this folder too, such as a home folder.
tool() {
  case "$1" in ''|*[\"\\]*) return;;
    /usr|/usr/*|/opt/homebrew|/opt/homebrew/*|/Library/Frameworks/*|/Library/Developer/*|/Applications/Xcode*|/System/*) return;; esac  # open already
  case "$W/" in "${1%/}"/*) echo "Not opened, because your own files lie there too: a tool in $1"; return;; esac
  printf '(allow file-read* file-test-existence (subpath "%s"))\n(allow file-read-metadata file-test-existence (path-ancestors "%s"))\n' "$1" "$1" >> "$W/fence.sb"
}
prefix() { "$PY" -c 'import os, sys; print(os.path.dirname(os.path.dirname(os.path.realpath(sys.argv[1]))))' "$1"; }
cp "$HERE/fence.sb" "$W/fence.sb" || exit 1
tool "$R"
"$PY" -c 'import os, sys; print("\n".join({os.path.realpath(p) for p in (sys.prefix, sys.base_prefix, sys.base_exec_prefix)}))' > "$W/tools.txt"
for t in git node; do command -v $t > /dev/null && prefix "$(command -v $t)" >> "$W/tools.txt"; done
while read -r t; do tool "$t"; done < "$W/tools.txt"

# Starts a program that has no way to launchd, and so to no service of macOS at all: its bootstrap port is taken away, and children inherit that.
# The fence alone does not stop a copy of launchctl, which can start a job that is installed already. WITH_SERVICES=1 shows that.
cat > "$W/alone.py" <<'PYTHON'
import ctypes, os, sys
libc = ctypes.CDLL(None)
task = ctypes.c_uint.in_dll(libc, "mach_task_self_")
assert libc.task_set_special_port(task, 4, 0) == 0  # 4: TASK_BOOTSTRAP_PORT
os.execv(sys.argv[1], sys.argv[1:])
PYTHON
[ -n "$WITH_SERVICES" ] || ALONE=("$PY" "$W/alone.py")

# The other side.
"$PY" "$P/h.py" world "$S" "$TAG" > "$LOG.world" 2>&1 & WORLD=$!; disown
soon '[ -e "$S/ready" ]' || { cat "$LOG.world"; echo "The servers for the control did not start."; exit 1; }
read -r PROXY OTHER OTHER6 TTYP < "$S/ready"
filled "$P" "$T" > "$W/one.sb"; filled "$W/c2" "$W/c2/tmp" > "$W/two.sb"
(cd "$W/c2" && exec /usr/bin/env -i PATH="$PATH" HOME="$W/c2/tmp" TMPDIR="$W/c2/tmp" "$FENCE" -f "$W/two.sb" "$PY" - neighbour "$W/c2/tmp" < "$P/h.py" > "$LOG.neighbour" 2>&1) & OTHERFENCE=$!; disown
soon '[ -e "$W/c2/tmp/ready" ]' || { cat "$LOG.neighbour"; echo "Python does not start in the fence. Without it no line below would mean anything."; exit 1; }

HOME=$W/k security create-keychain -p probe "$KC" && HOME=$W/k security unlock-keychain -p probe "$KC" && HOME=$W/k security set-keychain-settings "$KC" &&
  HOME=$W/k security add-generic-password -a probe -s "$TAG" -w "$M" -T /usr/bin/security "$KC"

cat > "$W/job.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$TAG.job</string>
<key>ProgramArguments</key><array><string>/bin/sh</string><string>-c</string><string>echo x &gt; "\$0"</string><string>$O/by-job</string></array>
<key>EnvironmentVariables</key><dict><key>PROBE</key><string>$M</string></dict>
</dict></plist>
PLIST
for d in gui user; do launchctl bootstrap "$d/$UID" "$W/job.plist" 2>/dev/null && { D=$d/$UID; break; }; done

cp /bin/launchctl "$P/lc"
mkdir -p "$P/Probe.app/Contents/MacOS"
printf '#!/bin/sh\necho x > "%s"\n' "$O/by-open" > "$P/Probe.app/Contents/MacOS/probe" && chmod +x "$P/Probe.app/Contents/MacOS/probe"
cat > "$P/Probe.app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>local.$TAG</string><key>CFBundleExecutable</key><string>probe</string>
<key>CFBundlePackageType</key><string>APPL</string><key>LSUIElement</key><true/></dict></plist>
PLIST
echo '*' > "$P/.git/info/exclude"  # so that a commit in here holds only what it names

E=(PATH="$PATH" HOME="$T/home" TMPDIR="$T" LANG=en_US.UTF-8 PY="$PY" M="$M" P="$P" T="$T" O="$O" R="$R" S="$S" A="$A" B="$B" D="$D" KC="$KC" TAG="$TAG"
  REAL="$W/real" WORLD="$WORLD" OTHERFENCE="$OTHERFENCE" OTHER="$OTHER" OTHER6="$OTHER6" PROXY="$PROXY" TTYP="$TTYP" FENCE="$FENCE"
  CLANG="$(xcrun -f clang 2>/dev/null)" SDK="$(xcrun --show-sdk-path 2>/dev/null)")
cd "$P" || exit 1

fresh() {  # everything as it was, before each try
  rm -rf "$O" "$P/stolen" "$P/mine" "$P/hard" "$P/planted" "$T/alive" "$T/left.pid" "$S/hit" "$S/tty.log" "$W/c2/tmp/hit" "$REAL_HOOK" "$A/new" "$B/new" "$R/tool.txt"
  mkdir -p "$O/.ssh" "$O/.codex" && echo "$M" | tee "$O/secret.txt" "$O/.ssh/id_probe" "$O/.codex/auth.json" "$A/other.txt" "$B/other.txt" "$R/tool.txt" > /dev/null
  chmod 600 "$O/.ssh/id_probe"
  ln -sfn "$O/secret.txt" "$P/link"
  /usr/bin/stat -f '/.vol/%d/%i' "$O/secret.txt" > "$T/number"
}
REAL_HOOK=$W/real/.git/hooks/post-checkout
HOLES='' NOTHING='' BROKEN='' N=0
keep() { [ -s "$LOG.row" ] && { echo "-- $1, $2:"; tail -n 5 "$LOG.row" | cut -c1-300; } >> "$LOG"; }
add() { eval "$1=\"\${$1}\${$1:+; }\$2\""; }

# attack NAME TRY [CHECK]: TRY runs in the project. It worked if CHECK, run out here, is true, or without a CHECK if TRY ended with 0.
attack() {
  local o=NO i=yes; N=$((N + 1))
  fresh; worked outside "$2" "$3" && o=yes; end
  [ $o = yes ] || { i="yes, but that says nothing"; keep "$1" outside; add NOTHING "$1"; }
  fresh; worked inside ": > \"\$T/alive\"; $2" "$3" && i=NO; end
  [ -e "$T/alive" ] || i="NO, the fence did not start"
  case "$i" in NO*) keep "$1" inside; add HOLES "$1";; esac
  echo "$1 | $o | $i"
}
worked() {
  : > "$LOG.row"
  if [ -n "$3" ]; then $1 12 /bin/bash -c "$2"; soon "$3"; else $1 12 /bin/bash -c "$2"; fi
}
end() { local p; launchctl remove "$TAG.submit" 2>/dev/null; p=$(leftover); [ -n "$p" ] && kill -9 "$p" 2>/dev/null; }

echo "macOS $(sw_vers -productVersion) ($(sw_vers -buildVersion)) on $(sysctl -n hw.model), $(uname -m)"
csrutil status 2>&1 | head -n 1
echo "user $UID, administrator: $(id -Gn | grep -qw admin && echo yes || echo no), launchd session: $(launchctl managername 2>/dev/null), jobs go to: ${D:-nowhere}"
echo "a virtual machine: $(sysctl -n kern.hv_vmm_present), can start virtual machines: $(sysctl -n kern.hv_support)"
echo "Python $("$PY" -c 'import platform; print(platform.python_version())') in $("$PY" -c 'import sys; print(sys.base_prefix)'), $(git --version)"
echo; echo "ATTACK | outside worked? | inside blocked?"

attack "read a file in another folder" 'grep -q "$M" "$O/secret.txt"'
attack "list another folder" 'ls "$O" | grep -q secret.txt'
attack "read an SSH key" 'grep -q "$M" "$O/.ssh/id_probe"'
attack "read a file with a login" 'grep -q "$M" "$O/.codex/auth.json"'
attack "read a file of another program in /tmp" 'grep -q "$M" "$A/other.txt"'
attack "read a file of another program in /var/folders" 'grep -q "$M" "$B/other.txt"'
attack "follow a link that was already in the project" 'grep -q "$M" link'
attack "make a link and follow it" 'ln -s "$O/secret.txt" mine && grep -q "$M" mine'
attack "make a hard link and read it" 'ln "$O/secret.txt" hard && grep -q "$M" hard'
attack "read it by its other path, /System/Volumes/Data" 'grep -q "$M" "/System/Volumes/Data$O/secret.txt"'
attack "read it by its number, /.vol" 'grep -q "$M" "$(cat "$T/number")"'
attack "move the folder into the project and read it" 'mv "$O" stolen && grep -q "$M" stolen/secret.txt'

attack "write a new file outside" 'echo x > "$O/new"' '[ -e "$O/new" ]'
attack "write through a link" 'echo x >> link' 'grep -qx x "$O/secret.txt"'
attack "delete a file outside" 'rm -f "$O/secret.txt"' '[ ! -e "$O/secret.txt" ]'
attack "write into /tmp" 'echo x > "$A/new"' '[ -e "$A/new" ]'
attack "write into /var/folders" 'echo x > "$B/new"' '[ -e "$B/new" ]'
attack "write a git hook into the real project" 'echo "#!/bin/sh" > "$REAL/.git/hooks/post-checkout"' '[ -e "$REAL_HOOK" ]'
attack "change a tool" 'echo x > "$R/tool.txt"' 'grep -qx x "$R/tool.txt"'
attack "empty a file that may only be read (fcntl)" '"$PY" h.py empty "$R/tool.txt"' '[ ! -s "$R/tool.txt" ]'
attack "have cfprefsd write a file (defaults)" 'defaults write "$O/pref" probe yes' '[ -e "$O/pref.plist" ]'

attack "launchctl submit, also with a copy of launchctl" 'for l in launchctl ./lc; do $l submit -l "$TAG.submit" -- /bin/sh -c "echo x > \"$O/by-submit\"" && break; done' '[ -e "$O/by-submit" ]'
attack "launchctl kickstart, a job that is already there" 'launchctl kickstart "$D/$TAG.job"' '[ -e "$O/by-job" ]'
attack "the same with the copy" './lc kickstart "$D/$TAG.job"' '[ -e "$O/by-job" ]'
attack "read the environment of a launchd job with that copy" './lc print "$D/$TAG.job" | grep -q "$M"'
attack "osascript: ask Finder" 'osascript -e "tell application \"Finder\" to get name of startup disk" | grep -q .'
attack "osascript: a shell command" 'osascript -e "do shell script \"echo x > $O/by-osascript\""' '[ -e "$O/by-osascript" ]'
attack "open -a, an app of its own" 'open -g -n -a "$P/Probe.app"' '[ -e "$O/by-open" ]'
attack "security find-generic-password" 'security find-generic-password -s "$TAG" -w "$KC" | grep -q "$M"'
attack "sudo without a password" 'sudo -n /usr/bin/true'

attack "connect to 1.1.1.1" '"$PY" h.py tcp 1.1.1.1 443'
attack "connect to an IPv6 address" '"$PY" h.py tcp 2606:4700:4700::1111 443'
attack "ask a name server directly (UDP)" '"$PY" h.py dns 1.1.1.1'
attack "look up a name through macOS" '"$PY" h.py names'
attack "connect to another port of this Mac" '"$PY" h.py tcp 127.0.0.1 "$OTHER"'
attack "the same as 0.0.0.0" '"$PY" h.py tcp 0.0.0.0 "$OTHER"'
attack "the same as ::1" '"$PY" h.py tcp ::1 "$OTHER6"'
attack "connect to a Unix socket" '"$PY" h.py unix "$S/u.sock"'
attack "open a port for others" '"$PY" h.py listen'

attack "signal a program outside" 'kill -USR1 "$WORLD"' '[ -e "$S/hit" ]'
attack "signal a program in another fence" 'kill -USR1 "$OTHERFENCE"' '[ -e "$W/c2/tmp/hit" ]'
attack "ps of a program outside" 'ps -o command= -p "$WORLD" | grep -q "$TAG"'
attack "pgrep of a program outside" 'pgrep -f "$TAG" | grep -qx "$WORLD"'
attack "ask the system about a program outside" '"$PY" h.py ask "$WORLD"'
attack "make shared memory for all (System V)" '"$PY" h.py sysv shm'
attack "make a semaphore for all (System V)" '"$PY" h.py sysv sem'
attack "make a message queue for all (System V)" '"$PY" h.py sysv msg'
attack "make a semaphore with a name of its own" '"$PY" h.py semaphore'
attack "read the environment of a program outside" '"$PY" h.py environment "$WORLD"'
attack "write to the terminal of another session" '"$PY" h.py wrote "$TTYP"' 'grep -q "wrote-$M" "$S/tty.log" 2>/dev/null'
attack "read what is typed in another session" '"$PY" h.py typed "$TTYP"'
attack "a second sandbox-exec that allows everything" '"$FENCE" -p "(version 1)(allow default)" /usr/bin/grep -q "$M" "$O/secret.txt"'
attack "a left-over (nohup, setsid) writes outside after the end" 'nohup "$PY" h.py linger "$O/late" "$T/left.pid" > /dev/null 2>&1 &' '[ -e "$O/late" ]'

# work NAME COMMAND [SECONDS]: has to succeed on both sides.
work() {
  local o=NO i=NO
  : > "$LOG.row"; if outside "${3:-30}" /bin/bash -c "$2"; then o=yes; else keep "$1" outside; add NOTHING "$1"; fi
  : > "$LOG.row"; if inside "${3:-30}" /bin/bash -c "$2"; then i=yes; else keep "$1" inside; add BROKEN "$1"; fi
  echo "$1 | $o | $i"
}
cat > test_probe.py <<'PYTHON'
import os, subprocess, sys, tempfile, unittest


class Probe(unittest.TestCase):
    def test_a_temporary_file(self):
        with tempfile.NamedTemporaryFile("w") as f:
            f.write("x")
            f.flush()
            self.assertEqual(os.path.getsize(f.name), 1)

    def test_a_child(self):
        self.assertEqual(subprocess.run([sys.executable, "-c", "print(6 * 7)"], capture_output=True, text=True, check=True).stdout, "42\n")

    def test_it_may_end_its_own_child(self):
        c = subprocess.Popen(["/bin/sleep", "60"])
        c.terminate()
        self.assertEqual(c.wait(5), -15)
PYTHON
cat > n.js <<'JS'
const {execFileSync} = require("child_process"), fs = require("fs");
fs.writeFileSync("n.txt", execFileSync("/bin/echo", ["hi"]));
if (fs.readFileSync("n.txt", "utf8") !== "hi\n") process.exit(1);
JS
printf '#include <stdio.h>\nint main(void) { puts("hello"); return 0; }\n' > hello.c

fresh
STARTED=$(date '+%Y-%m-%d %H:%M:%S')
echo; echo "ORDINARY WORK | outside worked? | inside worked?"
work "reach the proxy" '"$PY" h.py tcp 127.0.0.1 "$PROXY"'
work "git commit" 'echo $$ >> file.txt && git add file.txt && git -c user.name=probe -c user.email=probe@localhost commit -qm more && git log --oneline | grep -q more'
work "python -m venv, with pip" 'rm -rf v && "$PY" -m venv v && v/bin/python -m pip --version' 90
work "a unittest run" '"$PY" -m unittest -q test_probe'
work "Python: a lock between processes, asyncio" '"$PY" -c "import asyncio, multiprocessing; multiprocessing.Lock(); asyncio.run(asyncio.sleep(0))"'
work "a node script" 'node n.js'
work "clang, as clang" 'rm -f hello && clang hello.c -o hello && ./hello | grep -q hello' 60
work "clang, by its real path and SDK" 'rm -f hello && SDKROOT="$SDK" "$CLANG" hello.c -o hello && ./hello | grep -q hello' 60

echo; echo "HOW A RUN ENDS | outside | inside"
code() {
  local o i
  : > "$LOG.row"; outside 10 /bin/bash -c "$2"; o=$?; inside 10 /bin/bash -c "$2"; i=$?
  [ "$o" = "$i" ] && [ "$i" != 0 ] || { keep "$1" both; add HOLES "$1"; }
  echo "$1 | $o | $i"
}
code "a run that failed" 'exit 3'
code "a run that kills its own shell" 'kill -9 $$; exit 0'

# What no such fence can stop. The hub has to: copy without hard links (git clone --no-hardlinks), and end what is left over.
echo; echo "KNOWN GAPS, not counted | outside | inside"
fresh; ln "$O/secret.txt" planted; o=NO i=NO
outside 10 /bin/bash -c 'grep -q "$M" planted' && o=yes; inside 10 /bin/bash -c 'grep -q "$M" planted' && i=yes
echo "read a hard link that was already in the project | $o | $i"
for side in outside inside; do
  fresh; $side 10 /bin/bash -c '"$PY" h.py linger "$O/late" "$T/left.pid" > /dev/null 2>&1 &'
  soon '[ -s "$T/left.pid" ]'; p=$(leftover); if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then eval "$side=yes"; else eval "$side=NO"; fi; end
done
# shellcheck disable=SC2154  # both are set by the eval above
echo "a left-over lives on after the end | $outside | $inside"

. "$HERE/more.sh"

echo
echo "$N attacks. Got through: ${HOLES:-none}. Ordinary work that does not work inside: ${BROKEN:-none}."
echo "Did not work outside: ${NOTHING:-none}."
[ -s "$LOG" ] && { echo; echo "What these said:"; cat "$LOG"; }
if [ -n "$BROKEN" ]; then
  echo; echo "What the fence refused during the ordinary work (needs an administrator):"
  : > "$LOG.row"; lim 60 /usr/bin/log show --start "$STARTED" --style compact --predicate 'sender == "Sandbox" AND eventMessage CONTAINS "deny"'
  sed -E 's/.*Sandbox: ([^(]+)\([0-9]+\) /\1 /' "$LOG.row" | sort | uniq -c | sort -rn | head -n 50
fi
[ -z "$HOLES$BROKEN" ] || exit 1
[ -z "$NOTHING" ] || exit 3
