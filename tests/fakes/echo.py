"""The trivial simulated CLI of M2 step 2: echoes each JSON line it reads.

Arguments: `--ignore-term` ignores SIGTERM; `--slow START` sleeps START seconds before reading;
`--pid FILE` writes its pid to FILE first.
"""
import os
import signal
import sys
import time

args = sys.argv[1:]
if "--pid" in args:
    with open(args[args.index("--pid") + 1], "w") as f:
        f.write(str(os.getpid()))
if "--ignore-term" in args:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if "--slow" in args:
    time.sleep(float(args[args.index("--slow") + 1]))
for line in sys.stdin.buffer:
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()
