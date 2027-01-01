#!/usr/bin/env python3
"""Stands for GitHub's program gh. What it knows is in ~/gh.json: who is signed in (`login`), the repositories and the pull requests."""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

KNOWN = Path.home() / "gh.json"
known, args = json.loads(KNOWN.read_text()), sys.argv[1:]
with open(Path.home() / "gh.log", "a") as log:
    print(json.dumps(args), file=log)


def no(code, why):
    sys.exit(print(why, file=sys.stderr) or code)


if args[:2] == ["auth", "login"]:
    if "refuses" in known:
        no(1, known["refuses"])
    print("\n! First copy your one-time code: AB12-CD34\nOpen this URL to continue in your web browser: https://github.com/login/device", file=sys.stderr, flush=True)
    while not (Path.home() / "entered").exists():
        time.sleep(0.05)
    KNOWN.write_text(json.dumps(known | {"login": "ada"}))
    print("\u2713 Logged in as ada", file=sys.stderr)
    if "plain" in known:
        print("! Authentication credentials saved in plain text", file=sys.stderr)
elif args[:2] == ["auth", "logout"]:
    if args[4:] != ["--user", "ada"]:
        no(1, "unable to determine which account to log out of, please specify `--hostname` and `--user`")
    if "stuck" in known:
        no(1, "permission denied")
    KNOWN.write_text(json.dumps(known | {"login": None}))
elif not known["login"]:
    no(4, "To get started with GitHub CLI, please run:  gh auth login")
elif args[:2] == ["auth", "git-credential"]:
    if args[2] == "get":
        print("username=ada\npassword=the-token")
elif args[0] == "api":
    path = args[args.index("github.com") + 1]
    if "down" in known:
        no(1, "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com")
    if path == "user":
        print(json.dumps(known["login"]))
    elif found := re.fullmatch(r"repos/([^/]+/[^/]+)", path):
        if not (repo := known["repos"].get(found[1].lower())):
            no(1, "gh: Not Found (HTTP 404)")
        print(json.dumps(repo))
    elif found := re.fullmatch(r"repos/([^/]+/[^/]+)/pulls\?state=open&head=ada:(.+)", path):
        commit = lambda head: subprocess.run(["git", "-C", f"{known['root']}/{found[1]}.git", "rev-parse", head], capture_output=True, text=True).stdout.strip()  # noqa: E731
        print(json.dumps([{"number": 7, "commit": commit(pull["head"])} for pull in known["pulls"] if pull["head"] == found[2]]))
    elif (found := re.fullmatch(r"repos/([^/]+/[^/]+)/pulls", path)) and "POST" in args:
        if "says" in known:
            print(json.dumps({"message": "Validation Failed", "errors": [{"message": known["says"]}]}))
            no(1, "gh: Validation Failed (HTTP 422)")
        pull = json.loads(Path(args[args.index("--input") + 1]).read_text())
        KNOWN.write_text(json.dumps(known | {"pulls": [*known["pulls"], pull]}))
        print(json.dumps({"number": 7}))
    else:
        no(1, "gh: Not Found (HTTP 404)")
