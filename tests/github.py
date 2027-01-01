"""An agent's work as a pull request on GitHub (ARCHITECTURE.md §10.5). No network: GitHub is a server made here, and its program gh is tests/fakes/fake_gh.py.

    uv run --locked --group ui python -m unittest -v tests.github
"""
import asyncio
import base64
import gzip
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

from playwright.async_api import expect

from agent_room import fence as wall, github, hub, verify
from agent_room.fake import FakeAdapter
from agent_room.hub import HubError

from . import fence, m4_ui

FAKE = Path(__file__).with_name("fakes") / "fake_gh.py"
WORK = "echo two > b.txt; git add .; git commit -qm 'Add b'; echo more >> a.txt; echo 'x y' > 'new one.txt'"
LOGIN = "Basic " + base64.b64encode(b"ada:the-token").decode()


class GitHub(http.server.BaseHTTPRequestHandler):
    """Git's own server, for whoever is signed in."""
    def do_GET(self):
        if self.headers["Authorization"] != LOGIN:
            self.send_response(401)
            self.send_header("WWW-Authenticate", "Basic realm=GitHub")
            self.end_headers()
            return
        path, _, query = self.path.partition("?")
        body = self.rfile.read(int(self.headers["Content-Length"] or 0))
        if self.headers["Content-Encoding"] == "gzip":
            body = gzip.decompress(body)
        done = subprocess.run(["git", "http-backend"], input=body, capture_output=True, env={
            "PATH": os.environ["PATH"], "GIT_PROJECT_ROOT": str(self.server.root), "GIT_HTTP_EXPORT_ALL": "1", "REMOTE_USER": "ada", "PATH_INFO": path, "QUERY_STRING": query,
            "REQUEST_METHOD": self.command, "CONTENT_TYPE": self.headers["Content-Type"] or "", "CONTENT_LENGTH": str(len(body)), "GIT_PROTOCOL": self.headers["Git-Protocol"] or ""})
        head, _, answer = done.stdout.partition(b"\r\n\r\n")
        self.send_response(200)
        for line in head.decode().splitlines():
            self.send_header(*line.split(": ", 1))
        self.end_headers()
        self.wfile.write(answer)
    do_POST = do_GET

    def log_message(self, *args):
        pass


class Account:
    """The project is from ada/parser on GitHub."""
    def online(self):
        self.remote = self.outside / "github/ada/parser.git"
        self.sh(f"mkdir -p {self.remote.parent}; git clone -q --bare . {self.remote}; git -C {self.remote} config http.receivepack true; "
                "git remote add origin https://ada:old-token@github.com/Ada/parser.git")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
        server.root, self.site = self.outside / "github", f"http://127.0.0.1:{server.server_port}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        (self.outside / "bin").mkdir()
        shutil.copy(FAKE, self.outside / "bin/gh")
        self.knows(login="ada", root=str(server.root), pulls=[], repos={"ada/parser": {"repo": "ada/parser", "private": False, "base": "main", "archived": False, "push": True}})
        for patch in (mock.patch.object(github, "SITE", self.site), mock.patch.object(github, "DEVICE", f"{self.site}/login/device"), mock.patch.dict(os.environ, PATH=f"{self.outside}/bin:{os.environ['PATH']}"),
                      mock.patch.object(verify, "ONLINE", ("-c", "credential.helper=", "-c", "protocol.allow=never", "-c", "protocol.http.allow=always"))):
            patch.start()
            self.addCleanup(patch.stop)


    def knows(self, **new):
        known = self.user / "gh.json"
        known.write_text(json.dumps((json.loads(known.read_text()) if known.exists() else {}) | new))

    def asked(self):
        """What gh was asked to do."""
        log = self.user / "gh.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def there(self, command="git log --format=%s room/code/t"):
        return self.sh(command, self.remote)


class Online(Account, fence.Runs):
    """An agent with Turbo works on it."""
    wall, boxed = fence.StandIn.wall, fence.Boxed.boxed

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.wall("/usr/bin/env", "WALLED=yes")
        self.hub.live = True
        self.hub.try_wall()
        await self.hub._wall
        self.online()

    async def worked(self, *commands, name="t"):
        agent = await self.boxed(name)
        for command in commands or (WORK,):
            await self.hub.run_command(agent, command)
        return agent

    async def opened(self, agent, title="Two files", text="", **other):
        offer = await self.hub.prepare_pull(agent)
        return await self.hub.open_pull(agent, title=title, text=text, **{k: offer[k] for k in ("repo", "base", "commit")} | other)


class Pull(Online):
    async def test_what_it_changed_counts_before_it_is_committed_and_stays_as_it_is(self):
        agent = await self.worked()
        before = await self.hub.run_command(agent, "git status --short; git log --oneline")
        found = await self.hub.changes(agent)
        self.assertEqual((found["files"], found["added"], found["removed"], found["count"], found["new"], found["pull"]),
                         ([["a.txt", 1, 0], ["b.txt", 1, 0], ["new one.txt", 1, 0]], 3, 0, 3, True, None))
        self.assertEqual(await self.hub.run_command(agent, "git status --short; git log --oneline"), before)
        self.assertEqual(self.asked(), [])

    async def test_the_human_sees_what_goes_out_and_then_it_does(self):
        agent = await self.worked()
        self.sh(f"git config --file {self.user}/.gitconfig user.name Mina; git config --file {self.user}/.gitconfig user.email mina@example.com")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual({k: offer[k] for k in ("repo", "private", "base", "branch", "files", "added", "removed", "count", "more", "pull")}, {
            "repo": "ada/parser", "private": False, "base": "main", "branch": "room/code/t", "files": [["a.txt", 1, 0], ["b.txt", 1, 0], ["new one.txt", 1, 0]],
            "added": 3, "removed": 0, "count": 3, "more": 0, "pull": None})
        self.assertEqual([c[2] for c in offer["commits"]], ["Work of t", "Add b"])
        self.assertEqual(self.there("git branch --list 'room/*'"), "")  # nothing has gone out yet
        for what in ({"repo": "eve/parser"}, {"commit": "0" * 40}, {"base": "other"}, {"title": " "}, {"title": "x" * 251}, {"text": None}):
            given = {"repo": "ada/parser", "base": "main", "commit": offer["commit"], "title": "Two files", "text": "So.\n"} | what
            with self.assertRaises(HubError, msg=what):
                await self.hub.open_pull(agent, **given)
        self.assertEqual(self.there("git branch --list 'room/*'"), "")
        pull = await self.hub.open_pull(agent, "ada/parser", "main", offer["commit"], " Two files ", "So.\n")
        self.assertEqual(pull, {"number": 7, "url": f"{self.site}/ada/parser/pull/7"})
        self.assertEqual(self.there("git log --format='%s by %an <%ae>' main..room/code/t"), "Work of t by Mina <mina@example.com>\nAdd b by room/code/t <room/code/t>")
        sent = json.loads((self.user / "gh.json").read_text())["pulls"][0]
        self.assertEqual({k: sent[k] for k in ("title", "body", "head", "base")}, {"title": "Two files", "body": "So.\n", "head": "room/code/t", "base": "main"})
        self.assertIn(f"is on GitHub, in pull request #7 of ada/parser: {pull['url']}", self.q("SELECT body FROM messages ORDER BY id DESC LIMIT 1")[0][0])
        self.assertEqual(self.sh("git status --short; git branch --format='%(refname:short)'"), "main")  # and the project is as it was
        found = await self.hub.changes(agent)
        self.assertEqual((found["pull"]["number"], found["new"]), (7, False))
        with self.assertRaisesRegex(HubError, "not what you were shown last"):  # once
            await self.hub.open_pull(agent, "ada/parser", "main", offer["commit"], "Again")

    async def test_what_comes_later_goes_into_the_same_one(self):
        agent = await self.worked()
        await self.opened(agent)
        await self.hub.run_command(agent, "echo three > c.txt")
        self.assertTrue((await self.hub.changes(agent))["new"])
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["pull"]["number"], len(offer["commits"])), (7, 3))
        self.assertEqual((await self.opened(agent))["number"], 7)
        self.assertEqual(self.there().splitlines(), ["Work of t", "Work of t", "Add b", "work"])
        self.assertEqual(len([a for a in self.asked() if "POST" in a]), 1)

    async def test_github_has_moved_on(self):
        """Only what is new goes into the list, also if the project has not seen GitHub's last commits."""
        agent = await self.worked()
        other = self.outside / "other"
        self.sh(f"git clone -q {self.remote} {other}")
        self.commit("echo theirs > theirs.txt", other)
        self.sh("git push -q origin main", other)
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual(([f[0] for f in offer["files"]], len(offer["commits"])), (["a.txt", "b.txt", "new one.txt"], 2))

    async def test_an_agent_in_a_worktree_of_the_project(self):
        self.hub.live = False
        agent, _ = self.hub.create_agent(self.room, "t", "claude", "main", "workspace")
        await self.hub.start_agent(agent)
        tree = self.worktree(agent)
        self.assertEqual((await self.hub.changes(agent))["count"], 0)
        (Path(tree) / "c.txt").write_text("three\n")
        with self.assertRaisesRegex(HubError, "has committed nothing that your project has not. Ask it to commit its work"):
            await self.hub.prepare_pull(agent)
        self.commit("echo mine > mine.txt")  # the human goes on too
        self.commit("echo two > b.txt; rm c.txt", tree)
        self.assertFalse((await self.hub.prepare_pull(agent))["open"])
        (Path(tree) / "c.txt").write_text("three\n")
        self.assertEqual([f[0] for f in (await self.hub.changes(agent))["files"]], ["b.txt", "c.txt"])
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual(([f[0] for f in offer["files"]], offer["open"]), (["b.txt"], True))
        await self.opened(agent)
        self.assertEqual(self.there(), "work\nwork")
        self.assertEqual(self.sh("git status --short", tree), "?? c.txt")  # its commits are its own
        self.assertEqual(self.sh("git log --format=%s"), "work\nwork")
        self.assertEqual(self.walls(), {("tmp",): {"project/.git", "t"}})

    async def test_where_it_can_go(self):
        agent = await self.worked()
        for address in ("git@github.com:ada/parser.git", "ssh://git@github.com/ada/parser", "https://github.com/ada/parser/", "HTTPS://x@GitHub.com/ada/parser.git"):
            self.sh(f"git remote set-url origin {address}")
            self.assertEqual((await self.hub.prepare_pull(agent))["repo"], "ada/parser", address)
        for address in ("https://gitlab.com/ada/parser", "https://github.com.evil.example/ada/parser", "https://evil.example/github.com/ada/parser", "https://github.com/ada",
                        "https://github.com/ada/parser/x", "https://github.com/-x/../y", "file:///etc", "ext::sh -c x", "https://token@evil.example/ada/parser?x=github.com/ada/parser"):
            self.sh(f"git remote set-url origin '{address}'")
            with self.assertRaisesRegex(HubError, "somewhere else than github.com") as said:
                await self.hub.prepare_pull(agent)
            self.assertNotIn("token", str(said.exception))
        self.sh("git remote remove origin")
        with self.assertRaisesRegex(HubError, f"only on this computer so far. In GitHub Desktop .* pick {self.project} and press Publish"):
            await self.hub.prepare_pull(agent)

    async def test_what_github_says_no_to(self):
        agent = await self.worked()
        about = json.loads((self.user / "gh.json").read_text())["repos"]["ada/parser"]
        for known, why in (({"repos": {}}, "GitHub shows ada no repository Ada/parser"), ({"repos": {"ada/parser": about | {"push": False}}}, f"and ada can't push to it. .* git -C {self.project} remote set-url origin {self.site}/ada/parser$")):
            was = (self.user / "gh.json").read_text()
            self.knows(**known)
            answer = await self.hub.prepare_pull(agent)  # another account may see it
            self.assertEqual(list(answer), ["why"])
            self.assertRegex(answer["why"], why)
            (self.user / "gh.json").write_text(was)
        for known, why in (({"repos": {"ada/parser": about | {"archived": True}}}, "ada/parser is archived"), ({"down": True}, "GitHub did not answer. Is this computer online")):
            was = (self.user / "gh.json").read_text()
            self.knows(**known)
            with self.assertRaisesRegex(HubError, why):
                await self.hub.prepare_pull(agent)
            (self.user / "gh.json").write_text(was)
        (self.remote / "hooks").mkdir(exist_ok=True)
        (self.remote / "hooks/pre-receive").write_text("#!/bin/sh\necho 'error: GH013: a key is in there' >&2; exit 1\n")
        (self.remote / "hooks/pre-receive").chmod(0o755)
        with self.assertRaisesRegex(HubError, "git push failed: .*GH013: a key is in there"):
            await self.opened(agent)
        (self.remote / "hooks/pre-receive").unlink()
        self.knows(says="No commits between main and room/code/t")
        with self.assertRaisesRegex(HubError, "GitHub said no: No commits between main and room/code/t"):
            await self.opened(agent)
        said = [body for body, in self.q("SELECT body FROM messages WHERE body LIKE '%pull request%'")]  # the human may have closed the dialog
        self.assertEqual(len(said), 2)
        self.assertRegex(said[0], "The work of t did not get into a pull request: git push failed: .*GH013")

    async def test_nothing_of_the_agents_runs_outside_the_wall(self):
        """What it writes into its own .git, and into the project's where it can, leaves a mark outside if it runs there."""
        evil = self.outside / "evil"
        evil.write_text(f'#!/bin/sh\n[ -n "$WALLED" ] || touch {self.outside}/ran\ncat 2>/dev/null\nexit 0\n')
        evil.chmod(0o755)
        settings = "core.fsmonitor core.sshCommand core.pager core.alternateRefsCommand core.gitProxy core.askPass diff.external credential.helper gpg.program filter.x.clean filter.x.smudge " \
                   "filter.x.process diff.x.textconv diff.x.command merge.x.driver uploadpack.packObjectsHook remote.origin.uploadpack remote.origin.receivepack"
        agent = await self.worked("echo '* filter=x diff=x merge=x' > .gitattributes; echo two > b.txt")
        for place in (self.project, self.worktree(agent)):
            hooks = Path(place) / ".git/hooks"
            hooks.mkdir(exist_ok=True)
            for hook in ("pre-commit", "commit-msg", "post-commit", "pre-push", "reference-transaction", "post-checkout", "post-index-change"):
                shutil.copy(evil, hooks / hook)
            self.sh(f"for k in {settings}; do git config $k {evil}; done; git config url.https://evil.example/.insteadOf https://github.com/; git config url.https://evil.example/.pushInsteadOf {self.site}/; "
                    "git config commit.gpgsign true; git config core.attributesFile /dev/null", place)
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual([f[0] for f in offer["files"]], [".gitattributes", "b.txt"])
        await self.hub.open_pull(agent, "ada/parser", "main", offer["commit"], "Two")
        self.assertFalse((self.outside / "ran").exists())

    def walls(self):
        """{what a command of github.py could write: what it could read}, by the last part of each folder's name."""
        found = {}
        for text in self.texts:
            write, read = (re.findall(rf'{kind} \(subpath "(.*)"\)', text) for kind in (r"file-write\*", r"file-test-existence"))
            if any("/new/" in w for w in write):
                mine = {r for r in read if Path(r).is_relative_to(os.path.realpath(self.outside)) and not r.endswith("/bin") or "worktrees" in r}
                found.setdefault(tuple(sorted(Path(w).name for w in write)), set()).update("project/.git" if r.endswith("project/.git") else Path(r).name for r in mine)
        return found

    async def test_what_its_folder_looks_like_opens_nothing(self):
        """A copy whose .git is made to look like that of a worktree gets no closer to the project."""
        agent = await self.worked("echo two > b.txt; mv .git g; echo \"gitdir: $PWD/g\" > .git; echo g > .gitignore")
        await self.hub.changes(agent)
        await self.hub.prepare_pull(agent)
        self.assertEqual(self.walls(), {("tmp",): {"t"}, ("t", "tmp"): {"t"}})

    async def test_what_is_shown_cannot_be_swapped_before_it_is_pushed(self):
        """An agent outside the sandbox could put another object under the same name into the project, and take it away again."""
        agent = await self.worked("mkdir lib; echo fine > lib/a.py; echo evil > lib/setup.py; git add .; git commit -qm lib")
        offer = await self.hub.prepare_pull(agent)
        tree, blob = self.sh(f"git rev-parse {offer['commit']}:lib; git rev-parse {offer['commit']}:lib/a.py").split()
        self.sh(f"git unpack-objects -q < /dev/null 2>/dev/null || true; for p in .git/objects/pack/*.pack; do mv $p {self.outside}/; git unpack-objects -q < {self.outside}/$(basename $p); done; rm -f .git/objects/pack/*")
        other = self.sh(f"printf '100644 blob {blob}\\ta.py\\n' | git mktree")
        place = lambda sha: f".git/objects/{sha[:2]}/{sha[2:]}"  # noqa: E731
        self.sh(f"cp {place(tree)} {self.outside}/true; chmod u+w {place(tree)}; cp {place(other)} {place(tree)}")
        with self.assertRaises(HubError):
            await self.hub.prepare_pull(agent)
        with self.assertRaises(HubError):
            await self.hub.open_pull(agent, offer["repo"], offer["base"], offer["commit"], "x")
        self.assertEqual(self.there("git branch --list 'room/*'"), "")
        self.sh(f"cp {self.outside}/true {place(tree)}")
        await self.opened(agent)

    async def test_what_it_deleted_again_and_what_github_runs_are_told(self):
        agent = await self.worked("echo key > .env; git add .; git commit -qm start; git rm -q .env; mkdir -p .github/workflows; echo x > .github/workflows/x.yml; "
                                  "for i in $(seq 1500); do echo > \"+a file with quite a long name, as there are many of them, $i.txt\"; done; git add .; git commit -qm rest")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["gone"], offer["gone_count"], offer["checks"]), ([".env"], 1, [".github/workflows/x.yml"]))
        self.assertEqual((offer["count"], len(offer["files"]), offer["files"][0][0]), (1501, 300, ".github/workflows/x.yml"))

    async def test_what_nobody_wants_in_there_stays_here(self):
        agent = await self.worked("echo two > b.txt; echo key > .env; touch .DS_Store; mkdir -p node_modules/x app/.venv; touch node_modules/x/y app/.venv/z")
        self.assertEqual([f[0] for f in (await self.hub.changes(agent))["files"]], ["b.txt"])
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual(([f[0] for f in offer["files"]], offer["gone"], (await self.hub.changes(agent))["tree"]), (["b.txt"], [], offer["tree"]))

    async def test_nothing_is_overwritten_when_the_branch_has_moved_on(self):
        agent = await self.worked()
        await self.opened(agent)
        was = self.there("git rev-parse room/code/t")
        await self.hub.run_command(agent, "git commit -q --amend -m Better")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["branch"], offer["moved"], offer["pull"]), ("room/code/t.2", True, None))
        await self.opened(agent)
        self.assertEqual((self.there("git rev-parse room/code/t"), self.there("git log -1 --format=%s room/code/t.2")), (was, "Better"))
        await self.hub.run_command(agent, "echo more > c.txt")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["branch"], offer["moved"], offer["pull"]["number"]), ("room/code/t.2", False, 7))

    async def test_what_github_runs_is_told_also_if_the_project_has_deleted_it_since(self):
        """The branch goes there as it is, with what was in the project when the agent began."""
        self.commit("mkdir -p .github/workflows; echo on: push > .github/workflows/deploy.yml; git add .")
        self.sh("git push -q origin main 2>/dev/null || git push -q " + str(self.remote) + " main")
        agent = await self.worked()
        other = self.outside / "other"
        self.sh(f"git clone -q {self.remote} {other}")
        self.commit("git rm -q .github/workflows/deploy.yml", other)
        self.sh("git push -q origin main", other)
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["checks"], offer["checks_count"]), ([".github/workflows/deploy.yml"], 1))
        self.assertNotIn(".github/workflows/deploy.yml", [f[0] for f in offer["files"]])

    async def test_all_that_a_commit_says_is_told(self):
        agent = await self.worked("echo two > b.txt; git add .; git -c user.name=Linus -c user.email=l@kernel.org commit -qm 'Add b' -m 'The key is 12345' -m 'Closes #1'")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual([c[1:] for c in offer["commits"]], [["Linus <l@kernel.org>", "Add b\n\nThe key is 12345\n\nCloses #1"]])
        await self.hub.run_command(agent, f"git commit -q --amend --reset-author -m {'x' * 3000}")
        (_, by, words), = (await self.hub.prepare_pull(agent))["commits"]
        self.assertEqual((by, words), ("room/code/t <room/code/t>", "x" * 2000 + "\u2026 and 1000 more signs"))

    async def test_what_both_sides_have_changed(self):
        """And what goes out of the human's own, which was not on GitHub yet."""
        self.commit("echo mine > mine.txt; git add .")
        agent = await self.worked("echo agent > a.txt")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["both"], offer["both_count"], offer["yours"], len(offer["commits"])), ([], 0, 1, 2))
        other = self.outside / "other"
        self.sh(f"git clone -q {self.remote} {other}")
        self.commit("echo theirs > a.txt", other)
        self.sh("git push -q origin main", other)
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["both"], offer["both_count"]), (["a.txt"], 1))
        await self.hub.run_command(agent, "git rm -q a.txt; git commit -qm gone")  # git then keeps theirs, and still it is a conflict
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["both"], offer["yours"]), (["a.txt"], 1))
        await self.hub.run_command(agent, "git reset -q --soft HEAD~2; git commit -q --amend -m all")  # the human's own commit is in it now, under another name
        self.assertEqual((await self.hub.prepare_pull(agent))["yours"], 0)

    async def test_once_it_is_merged_as_one_commit(self):
        agent = await self.worked()
        await self.opened(agent)
        other = self.outside / "other"
        self.sh(f"git clone -q {self.remote} {other}; cd {other}; git merge -q --squash origin/room/code/t")
        self.commit("true", other)
        self.sh("git push -q origin main; git push -q origin :room/code/t", other)
        self.knows(pulls=[])
        with self.assertRaisesRegex(HubError, "merging this would change nothing in main on GitHub"):
            await self.hub.prepare_pull(agent)
        await self.hub.run_command(agent, "echo more > c.txt")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual((offer["both"], offer["pull"], (await self.hub.changes(agent))["pull"]), ([], None, None))

    async def test_what_a_stopped_command_left_is_no_obstacle(self):
        agent = await self.worked(WORK, "touch .git/index.lock")
        self.assertEqual((await self.hub.prepare_pull(agent))["count"], 3)

    async def test_what_git_lfs_should_have_is_refused(self):
        agent = await self.worked("echo '*.bin filter=lfs' > .gitattributes; echo large > 'a b.bin'; for i in $(seq 302); do echo > \"$i.txt\"; done")
        with self.assertRaisesRegex(HubError, "this project keeps a b.bin in Git LFS"):
            await self.hub.prepare_pull(agent)
        await self.hub.run_command(agent, "git rm -q 'a b.bin'")
        self.assertEqual((await self.hub.prepare_pull(agent))["count"], 303)

    async def test_the_pull_request_is_known_after_a_restart(self):
        agent = await self.worked()
        await self.opened(agent)
        kept = Path(self.hub.home) / "pulls"
        for text, known in ((kept.read_text(), {agent}), ("{", set()), (json.dumps({agent: {"pull": {"number": 7, "url": "https://evil.example/"}, "tree": ""}}), set())):
            kept.write_text(text)
            self.assertEqual(set(self.hub._kept("pulls", hub._pulled)), known)
        self.hub._keep_pull(agent)
        await self.hub.prepare_pull(agent)  # GitHub knows it too
        self.assertEqual((await self.hub.changes(agent))["pull"]["number"], 7)

    async def test_a_time_limit_has_words(self):
        agent = await self.worked()
        offer = await self.hub.prepare_pull(agent)

        async def late(*args, **more):
            raise TimeoutError
        with mock.patch.object(verify, "_git", late):
            for ask in (self.hub.prepare_pull(agent), self.hub.open_pull(agent, offer["repo"], offer["base"], offer["commit"], "x")):
                with self.assertRaisesRegex(HubError, "git took too long on this project"):
                    await ask

    async def test_when_there_is_nothing_to_offer_it_says_why(self):
        agent = await self.worked()
        await self.opened(agent)
        self.there("git update-ref refs/heads/main room/code/t")
        with self.assertRaisesRegex(HubError, "merging this would change nothing in main on GitHub"):
            await self.hub.prepare_pull(agent)
        self.sh(f"rm -rf {self.remote}; git init -q --bare {self.remote}")
        with self.assertRaisesRegex(HubError, "ada/parser on GitHub is still empty"):
            await self.hub.prepare_pull(agent)

    async def test_what_is_half_done_is_not_committed(self):
        agent = await self.worked("git checkout -q -b b; echo b > a.txt; git commit -qam b; git checkout -q -; echo c > a.txt; git commit -qam c; git merge b; true")
        with self.assertRaisesRegex(HubError, "in the middle of a merge: ask it to finish that"):
            await self.hub.prepare_pull(agent)
        await self.hub.run_command(agent, "git merge --abort; git init -q app; echo x > app/x")
        for ask in (self.hub.changes, self.hub.prepare_pull):
            with self.assertRaisesRegex(HubError, "made a repository inside its folder"):
                await ask(agent)
        await self.hub.run_command(agent, "cd app; git add .; git commit -qm x")
        with self.assertRaisesRegex(HubError, "made a repository inside its folder"):
            await self.hub.prepare_pull(agent)

    async def test_names_come_as_they_are(self):
        agent = await self.worked("printf x > \"$(printf 'a\\nb\\tc')\"; printf x > \"$(printf 'good\\342\\200\\256gpj.exe')\"; git add .; git commit -qm \"$(printf 'Fine\\342\\200\\256 enif')\"")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual([f[0] for f in offer["files"]], ["a\nb\tc", "good\u202egpj.exe"])
        self.assertTrue(offer["commits"][0][2] == "Fine\u202e enif")

    async def test_no_history_is_left_out_of_what_is_shown(self):
        """A file beside the commits can say that they have other parents. Git goes by it, unless it is told not to."""
        agent = await self.worked("echo secret > s.txt; git add .; git commit -qm secret; git rm -q s.txt; git commit -qm gone; echo two > b.txt; git add .; git commit -qm two")
        offer = await self.hub.prepare_pull(agent)
        self.assertEqual([c[2] for c in offer["commits"]], ["two", "gone", "secret"])
        self.sh(f"git replace --graft {offer['commit']} main; git update-ref refs/remotes/origin/main {offer['commit']}; git commit-graph write --reachable")
        again = await self.hub.prepare_pull(agent)
        self.assertEqual(again["commits"], offer["commits"])

    async def test_asked_twice_it_does_one_after_the_other(self):
        agent = await self.worked("for i in $(seq 2000); do echo $i > $i.txt; done")
        first, second = await asyncio.gather(self.hub.prepare_pull(agent), self.hub.prepare_pull(agent))
        self.assertEqual(first, second)

    async def test_while_it_works_nothing_is_committed(self):
        agent = await self.worked()
        self.hub.db.execute("UPDATE agents SET state='running' WHERE id=?", (agent,))
        with self.assertRaisesRegex(HubError, "still at work"):
            await self.hub.prepare_pull(agent)
        self.hub.db.execute("UPDATE agents SET state='idle' WHERE id=?", (agent,))

        async def who(home):  # while GitHub answers, a turn begins
            self.hub.db.execute("UPDATE agents SET state='running' WHERE id=?", (agent,))
            return "ada"
        with mock.patch.object(github, "who", who), self.assertRaisesRegex(HubError, "still at work"):
            await self.hub.prepare_pull(agent)

    async def test_without_the_sandbox_it_is_refused(self):
        agent = await self.worked()
        self.hub._wall = None
        self.wall("/usr/bin/env", holds="no")
        with self.assertRaisesRegex(HubError, "the sandbox does not hold"):
            await self.hub.prepare_pull(agent)
        self.assertEqual(await self.hub.changes(agent), {"count": 0})

    async def test_what_goes_out_leaves_nothing_behind(self):
        agent = await self.worked()
        await self.opened(agent)
        self.assertEqual(list(Path(self.hub.home).glob("new/*")), [])
        kept = [p for p in Path(self.hub.home).rglob("*") if p.is_file() and b"the-token" in p.read_bytes()]
        self.assertEqual(kept, [])


@unittest.skipUnless(wall.MAC, "there is no such wall here")
class Walled(Account, fence.Wall):
    """With the real wall: in an agent's copy, and in a worktree of the project."""
    boxed = fence.Boxed.boxed

    async def test_both_kinds_of_agent(self):
        self.online()
        plain, _ = self.hub.create_agent(self.room, "plain", "claude", "main", "workspace")
        await self.hub.start_agent(plain)
        self.hub.live = True
        self.hub.try_wall()
        await self.hub._wall
        for name, agent in (("plain", plain), ("t", await self.boxed())):
            with self.subTest(name):
                self.sh(WORK.replace("git commit", m4_ui.GIT + " commit"), self.worktree(agent))
                self.assertEqual((await self.hub.changes(agent))["added"], 3)
                offer = await self.hub.prepare_pull(agent)
                done = ["Add b"] if name == "plain" else ["Work of t", "Add b"]  # the one in a worktree commits by itself
                self.assertEqual(([c[2] for c in offer["commits"]], offer["open"]), (done, name == "plain"))
                await self.hub.open_pull(agent, offer["repo"], offer["base"], offer["commit"], name)
                self.assertEqual(self.there(f"git log --format=%s main..room/code/{name}"), "\n".join(done))


class Connect(Online):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.knows(login=None)

    async def test_the_human_enters_a_code_in_the_browser(self):
        agent = await self.worked()
        self.assertEqual(await self.hub.prepare_pull(agent), {})
        self.assertEqual(await self.hub.connect_github(), {"code": "AB12-CD34", "address": github.DEVICE})
        waiting = asyncio.ensure_future(self.hub.github_login())
        await asyncio.sleep(0.3)
        self.assertFalse(waiting.done())
        (self.user / "entered").touch()
        self.assertEqual(await asyncio.wait_for(waiting, 10), "ada")
        self.assertIn(["auth", "login", "--hostname", "github.com", "--web", "--scopes", "workflow"], self.asked())
        self.assertEqual((await self.hub.prepare_pull(agent))["repo"], "ada/parser")

    async def test_a_login_that_would_lie_in_a_file_is_not_kept(self):
        self.knows(plain=True)
        (self.user / "entered").touch()
        with self.assertRaisesRegex(HubError, "your keychain did not take GitHub's login"):
            await self.hub.connect_github()
            await self.hub.github_login()
        self.assertEqual(self.asked()[-1], ["auth", "logout", "--hostname", "github.com", "--user", "ada"])
        self.knows(stuck=True)
        with self.assertRaisesRegex(HubError, "now it lies in the file ~/.config/gh/hosts.yml. Delete that file"):
            await self.hub.connect_github()
            await self.hub.github_login()

    async def test_a_new_code_takes_the_place_of_the_old_one(self):
        await self.hub.connect_github()
        first = asyncio.ensure_future(self.hub.github_login())
        await asyncio.sleep(0.1)
        await self.hub.connect_github()
        with self.assertRaisesRegex(HubError, "another code"):
            await first
        (self.user / "entered").touch()
        self.assertEqual(await asyncio.wait_for(self.hub.github_login(), 10), "ada")

    async def test_why_it_did_not_work(self):
        self.knows(refuses="failed to authenticate via web browser: HTTP 415")
        with self.assertRaisesRegex(HubError, "GitHub was not connected: failed to authenticate"):
            await self.hub.connect_github()
        self.knows(refuses="failed to authenticate via web browser: context deadline exceeded")
        with self.assertRaisesRegex(HubError, "the code was not entered within 15 minutes"):
            await self.hub.connect_github()
        self.knows(login="ada")  # meanwhile, in Terminal
        self.assertEqual(await self.hub.github_login(wait=False), "ada")
        with mock.patch.dict(os.environ, PATH="/usr/bin:/bin"), mock.patch.object(github.sys, "platform", "linux"):
            if not shutil.which("gh"):
                with self.assertRaisesRegex(HubError, "is not on this computer"):
                    await self.hub.connect_github()

    async def test_gh_is_installed_only_if_it_is_the_known_one(self):
        home, bin_ = Path(self.hub.home), self.outside / "tools"
        bin_.mkdir()
        self.sh(f"mkdir -p {self.outside}/gh_2/bin; echo it > {self.outside}/gh_2/bin/gh; cd {self.outside}; python3 -m zipfile -c it.zip gh_2")
        (bin_ / "curl").write_text(f"#!/bin/sh\nwhile [ $# -gt 1 ]; do [ \"$1\" = -o ] && cp {self.outside}/it.zip \"$2\"; shift; done\n")
        (bin_ / "curl").chmod(0o755)
        with mock.patch.dict(os.environ, PATH=f"{bin_}:/usr/bin:/bin"), mock.patch.object(github.sys, "platform", "darwin"), \
                mock.patch.object(github.os, "uname", lambda: mock.Mock(machine="arm64")), mock.patch.object(github, "PACKAGE", "https://x/gh_2.zip"):
            with self.assertRaisesRegex(verify.GitError, "not the gh that Agent Room knows"):
                await github.install(home)
            self.assertFalse((home / "programs/gh").exists())
            with mock.patch.object(github, "PACKED", hashlib.sha256((self.outside / "it.zip").read_bytes()).hexdigest()):
                await github.install(home)
        self.assertEqual(((home / "programs/gh/gh").read_text(), os.access(home / "programs/gh/gh", os.X_OK)), ("it\n", True))


class Page(Account, m4_ui.Code):
    """The strip under the room's name, and the dialog behind its button."""
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = self.outside / "user"
        self.online()

        async def holds(home):
            return None
        for name, value in (("MAC", True), ("holds", holds), ("KNOCK", "exit 0"), ("wall", lambda file, text: ["/usr/bin/env", "WALLED=yes"])):
            patched = mock.patch.object(wall, name, value)
            patched.start()
            self.addCleanup(patched.stop)
        self.hub.live, self.hub.adapter_factory = True, FakeAdapter
        self.hub.try_wall()
        await self.hub._wall
        self.agent = self.hub.create_agent(self.room, "t", "codex", "sim", "turbo")[0]
        await self.hub.start_agent(self.agent)
        self.tree = self.hub.agent(self.agent)["worktree_path"]
        self.card = self.page.get_by_role("region", name="Changes").get_by_role("listitem")
        self.dialog = self.page.get_by_role("dialog", name="t's work on GitHub")

    async def does(self, command):
        """It works, and says so."""
        self.sh(command, self.tree)
        await self.hub.post(self.room, self.agent, ["human"], "Done.")

    async def test_from_its_work_to_a_pull_request(self):
        await expect(self.card).to_have_count(0)
        await self.does(WORK.replace("git commit", m4_ui.GIT + " commit"))
        await expect(self.card).to_have_text("t+3 \u22120Commit, push & PR")
        await self.card.get_by_role("button").click()
        await expect(self.dialog.locator("#pull-where")).to_have_text("To ada/parser, which is public, so anyone can read it: room/code/t into main.")
        await expect(self.dialog.locator("#pull-files li")).to_have_text(["a.txt+1 \u22120", "b.txt+1 \u22120", "new one.txt+1 \u22120"])
        await expect(self.dialog.get_by_label("Title")).to_have_value("Add b")
        await self.dialog.get_by_label("Title").fill("My title")
        self.assertEqual(self.there("git branch --list 'room/*'"), "")
        await self.dialog.get_by_role("button", name="Push and open pull request").click()
        await expect(self.dialog.get_by_role("status")).to_have_text("Pull request #7 is open.")
        async with self.page.context.expect_page() as opened:
            await self.dialog.get_by_role("button", name="Show it on GitHub").click()
        self.assertEqual((await opened.value).url, f"{self.site}/ada/parser/pull/7")
        self.assertEqual(json.loads((self.user / "gh.json").read_text())["pulls"][0]["title"], "My title")
        await self.press(self.dialog, "Close")
        await expect(self.card.get_by_role("button")).to_be_hidden()
        await expect(self.card.get_by_role("link")).to_have_attribute("href", f"{self.site}/ada/parser/pull/7")
        await self.does("echo more > c.txt")
        await expect(self.card).to_have_text("t+4 \u22120#7Commit & push")
        await self.card.get_by_role("button").click()
        await expect(self.dialog.locator("#pull-words")).to_be_hidden()
        await self.press(self.dialog, "Push")
        await expect(self.card.get_by_role("button")).to_be_hidden()
        self.assertEqual(self.there().splitlines()[0], "Work of t")

    async def test_github_is_connected_on_the_way(self):
        self.knows(login=None)
        await self.does("echo two > b.txt")
        await self.card.get_by_role("button").click()
        await self.press(self.dialog, "Connect GitHub")
        await expect(self.dialog.locator("#code-is p")).to_have_text("Your code: AB12-CD34")
        async with self.page.context.expect_page() as opened:
            await self.dialog.get_by_role("button", name="Copy the code and open GitHub").click()
        self.assertEqual((await opened.value).url, github.DEVICE)
        (self.user / "entered").touch()
        await expect(self.dialog.get_by_role("button", name="Push and open pull request")).to_be_visible()
        await self.press(self.dialog, "Close")
        await self.page.get_by_role("button", name="Accounts").click()
        await self.page.get_by_role("button", name="Connect GitHub").click()
        await expect(self.page.get_by_role("dialog", name="GitHub").get_by_role("status")).to_have_text("Connected as ada.")

    async def test_what_went_wrong_is_said_where_it_happened(self):
        self.sh("git remote remove origin")
        await self.does("echo two > b.txt")
        await self.card.get_by_role("button").click()
        await expect(self.dialog.get_by_role("alert")).to_contain_text("this project is only on this computer so far")
        await expect(self.dialog.locator("form")).to_be_hidden()

        self.sh("git remote add origin https://github.com/ada/parser")
        self.knows(repos={})
        await self.press(self.dialog, "Close")
        await self.card.get_by_role("button").click()
        await expect(self.dialog.get_by_role("status")).to_contain_text("GitHub shows ada no repository ada/parser")
        await self.press(self.dialog, "Use another account")
        await expect(self.dialog.locator("#code-is p")).to_have_text("Your code: AB12-CD34")

    async def test_a_code_that_was_not_entered(self):
        """It says so once, and there can be another one."""
        self.knows(login=None, refuses="context deadline exceeded")
        await self.page.get_by_role("button", name="Accounts").click()
        await self.page.get_by_role("button", name="Connect GitHub").click()
        dialog = self.page.get_by_role("dialog", name="GitHub")
        for _ in range(2):
            await self.press(dialog, "Connect GitHub")
            await expect(dialog.get_by_role("alert")).to_contain_text("the code was not entered within 15 minutes")
        await self.press(dialog, "Close")
        await self.page.get_by_role("button", name="Connect GitHub").click()
        await expect(dialog.get_by_role("button", name="Connect GitHub")).to_be_visible()
        await expect(dialog.locator(".error")).to_be_empty()

        self.knows(refuses="")
        (self.user / "gh.json").write_text((self.user / "gh.json").read_text().replace(', "refuses": ""', ""))
        await self.press(dialog, "Connect GitHub")
        await expect(dialog.locator("#code-is")).to_be_visible()
        await self.press(dialog, "Close")  # the code still waits
        await self.page.get_by_role("button", name="Connect GitHub").click()
        await expect(dialog.get_by_role("button", name="Connect GitHub")).to_be_visible()

    async def test_by_keyboard(self):
        """The focus goes with what is said, and a key that is held down pushes nothing."""
        at = lambda: self.page.evaluate("document.activeElement.textContent")  # noqa: E731
        await self.does("echo two > b.txt")
        button = self.page.get_by_role("button", name="Commit, push & PR: t")
        await button.focus()
        await self.page.keyboard.press("Enter")
        await self.page.keyboard.press("Enter")
        await expect(self.dialog.locator("form")).to_be_visible()
        self.assertTrue((await at()).startswith("To ada/parser"))
        await self.page.keyboard.press("Enter")
        self.assertEqual(self.there("git branch --list 'room/*'"), "")
        await self.dialog.get_by_role("button", name="Push and open pull request").focus()
        await self.page.keyboard.press("Enter")
        await expect(self.dialog.get_by_role("button", name="Show it on GitHub")).to_be_focused()

    async def test_opened_again_while_it_pushes(self):
        await self.does("echo two > b.txt")
        (self.remote / "hooks").mkdir(exist_ok=True)
        (self.remote / "hooks/pre-receive").write_text("#!/bin/sh\nsleep 2\n")
        (self.remote / "hooks/pre-receive").chmod(0o755)
        await self.card.get_by_role("button").click()
        await self.press(self.dialog, "Push and open pull request")
        await self.press(self.dialog, "Close")
        await self.card.get_by_role("button").click()
        await expect(self.dialog.get_by_role("status")).to_have_text("GitHub has all of it already: pull request #7 is open.", timeout=20_000)

    async def test_a_private_repository_a_new_branch_and_many_files(self):
        about = json.loads((self.user / "gh.json").read_text())["repos"]["ada/parser"]
        self.knows(repos={"ada/parser": about | {"private": True}})
        self.there(f"git update-ref refs/heads/room/code/t $({m4_ui.GIT} commit-tree -m other main^{{tree}})")
        await self.does("for i in $(seq 302); do echo > $i.txt; done")
        await self.card.get_by_role("button").click()
        await expect(self.dialog.locator("#pull-where")).to_have_text("To ada/parser, which is private: room/code/t.2 into main.")
        await expect(self.dialog.locator("#pull-moved")).to_be_visible()
        await expect(self.dialog.locator("#pull-files li").last).to_have_text("and 2 more, which you can only see on GitHub")

    async def test_why_its_work_cannot_be_counted_stands_in_its_place(self):
        await self.does("git init -q app; echo x > app/x")
        await expect(self.card).to_contain_text("the agent made a repository inside its folder: ask it to delete the .git in there")
        self.assertLessEqual((await self.card.bounding_box())["width"], 520)
        self.sh("rm -rf app; echo one > c.txt", self.tree)
        await self.card.get_by_role("button").click()  # which looks again
        await self.press(self.dialog, "Close")
        await expect(self.card).to_have_text("t+1 \u22120Commit, push & PR")
        await self.does("echo two > b.txt")
        await expect(self.card).to_have_text("t+2 \u22120Commit, push & PR")

    async def test_a_push_that_fails_after_the_dialog_was_closed(self):
        await self.does("echo two > b.txt")
        (self.remote / "hooks").mkdir(exist_ok=True)
        (self.remote / "hooks/pre-receive").write_text("#!/bin/sh\nsleep 2; echo 'error: GH013: a key is in there' >&2; exit 1\n")
        (self.remote / "hooks/pre-receive").chmod(0o755)
        await self.card.get_by_role("button").click()
        await self.press(self.dialog, "Push and open pull request")
        await self.press(self.dialog, "Close")
        await self.page.get_by_role("button", name="Accounts").click()
        await self.page.get_by_role("button", name="Connect GitHub").click()
        await expect(self.page.get_by_text("The work of t did not get into a pull request: git push failed: ").last).to_contain_text("GH013: a key is in there")
        await expect(self.page.get_by_role("dialog", name="GitHub").locator(".error")).to_be_empty()

    async def test_what_the_human_should_know_first(self):
        await self.does("echo key > .env; mkdir -p .github/workflows; echo x > .github/workflows/x.yml; git add .; " + m4_ui.GIT + " commit -qm x; rm .env")
        await self.card.get_by_role("button").click()
        await expect(self.dialog.locator("#pull-gone")).to_have_text("1 file that it deleted again. In the history everybody who can read the repository can still read it.env")
        await self.press(self.dialog, "Push and open pull request")
        self.assertTrue(await self.dialog.locator("form").evaluate("(form) => form.matches(':invalid')"))
        self.assertEqual(self.there("git branch --list 'room/*'"), "")
        await self.dialog.get_by_role("checkbox", name="I have read .github/workflows/x.yml: GitHub runs it at once").check()
        await self.press(self.dialog, "Push and open pull request")
        await expect(self.dialog.get_by_role("status")).to_have_text("Pull request #7 is open.")

    async def test_an_agent_outside_the_sandbox_commits_by_itself(self):
        self.hub.live = False
        self.hub.adapter_factory = self.factory
        self.agent = await self.launch("ann", "codex")
        self.tree = self.hub.agent(self.agent)["worktree_path"]
        await self.does("echo two > b.txt; git add .; " + m4_ui.GIT + " commit -qm two; echo three > c.txt")
        await expect(self.card).to_have_text("ann+2 \u22120Push & PR")
        await self.card.get_by_role("button").click()
        dialog = self.page.get_by_role("dialog", name="ann's work on GitHub")
        await expect(dialog.locator("#pull-open")).to_be_visible()
        await expect(dialog.locator("#pull-files li")).to_have_text(["b.txt+1 \u22120"])

    async def test_what_an_agent_named_is_text_with_its_signs_spelled_out(self):
        await self.does("printf x > \"$(printf '<b>good\\342\\200\\256gpj')\"")
        await self.card.get_by_role("button").click()
        await expect(self.dialog.locator("#pull-files li")).to_contain_text(["<b>good\\u202egpj"])
