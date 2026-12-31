"""Regression tests for the third M1 remediation (M1_REMEDIATION_3.md).

    uv run --locked python -m unittest -v tests.remediation3_m1

The auditor's round-2 checks are kept as written in tests/audit_m1_round2.py. These tests cover the
contract that replaced legacy migration (an incompatible database is refused and left as it was)
and the other members of each class of defect M1_REVERIFICATION_2.md found. Each test names the
finding whose class it guards. Only temporary homes, synthetic values, fake adapters and loopback.
"""
import asyncio
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from agent_room.fake import FakeAdapter
from agent_room.hub import DB_NAME, Hub, HubError
from agent_room.sanitize import REDACTED, sanitize, scrub

from .util import Held, HubCase, ServerCase, until

ROOT = Path(__file__).parent.parent
LEGACY = sorted((Path(__file__).parent / "legacy_schemas").glob("*.sql"))  # the experimental schemas 1, 2 and 3
SCHEMA = 5
PROTECTED = "touches Agent Room or provider credential storage"
ABORT = "BEGIN SELECT RAISE(ABORT, 'simulated write failure'); END"
# None of these is a credential. Each is a known shape with the parts of it that must not survive.
HUB_TOKEN = "aroom_" + "Q" * 43
SHAPES = {
    "hub token": (HUB_TOKEN, ["Q" * 20]),
    "bearer": ("Bearer AbCdEfGh12345678", ["AbCdEfGh12345678"]),
    "bearer in a URL": ("Bearer%20UrLbEaReR12345678", ["UrLbEaReR12345678"]),
    "anthropic": ("sk-ant-api03-ANTHRKEY_anthrkey-0123456789", ["ANTHRKEY", "anthrkey", "0123456789"]),
    "openai": ("sk-proj-OPENAIKEYopenaikey01", ["OPENAIKEY"]),
    "github": ("ghp_GITHUBTOKENgithubtoken12", ["GITHUBTOKEN"]),
    "github pat": ("github_pat_PATPATPAT_patpatpat_0123", ["PATPATPAT", "patpatpat"]),
    "aws": ("AKIAIOSFODNN7EXAMPLE", ["IOSFODNN7EXAMPLE"]),
    "aws temporary": ("ASIAIOSFODNN7TEMPKEY", ["IOSFODNN7TEMPKEY"]),
    "google": ("AIza" + "G" * 35, ["G" * 20]),
    "slack": ("xoxb-SLACKTOKEN-slacktoken", ["SLACKTOKEN", "slacktoken"]),
    "slack app": ("xapp-SLACKAPP-slackapp01", ["SLACKAPP", "slackapp01"]),
    "bearer url-encoded": ("Bearer%20UrLeNc%2BoDeD%3D12345678", ["UrLeNc", "oDeD", "12345678"]),
    "jwt": ("eyJHEADERhdr.PAYLOADpayload.SIGNATUREsig", ["HEADERhdr", "PAYLOADpayload", "SIGNATUREsig"]),
    "jwe": ("eyJJWEHEADER.JWEKEYJWEKEY.JWEIVJWEIV.JWECIPHERTEXT.JWETAGJWETAG", ["JWEKEYJWEKEY", "JWEIVJWEIV", "JWECIPHERTEXT", "JWETAGJWETAG"]),
    "jwe direct": ("eyJJWEDIRHDR..DIRIVDIRIV.DIRCIPHERTEXT.DIRTAGDIRTAG", ["DIRIVDIRIV", "DIRCIPHERTEXT", "DIRTAGDIRTAG"]),
    "sd-jwt": ("eyJSDJWTHDR.SDPAYLOADsd.SDSIGNATUREsd~WyJESCLOSUREone~WyJESCLOSUREtwo~", ["SDPAYLOADsd", "ESCLOSUREone", "ESCLOSUREtwo"]),
    "pem": ("-----BEGIN RSA PRIVATE KEY-----\nMIIPEMBODY+/=\n-----END RSA PRIVATE KEY-----", ["MIIPEMBODY"]),
    "pgp": ("-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nlQPGPBODY+/=\n-----END PGP PRIVATE KEY BLOCK-----", ["lQPGPBODY"]),
    "pem ed25519": ("-----BEGIN ED25519 PRIVATE KEY-----\nMC4EDBODY\n-----END ED25519 PRIVATE KEY-----", ["MC4EDBODY"]),
}
# What may stand between two secrets, or before the first: nothing, punctuation, white space, and the ways
# text spells a separator with letters and digits (an escape in JSON or repr(), a URL escape).
SEPARATORS = ("", "_", "-", ".", "/", "=", ":", ",", " ", "\n", "\t", '"', "'", "&", ";", "|", "+", "~", "@", "?", "#",
              "(", "[", "{", "<", "\\", "__", "._-", "\\n", "\\t", "\\u0020", "\\x20", "%20", "%0A", "\x1b[0m")
PREFIXES = ("", "x_", "id-", "mcp__srv__", "see ", "k=", "%3D", "\\n", "\x1b[33m")
# Every prefix but `sk-` is taken wherever it stands, so these shapes may also follow a letter or a digit directly.
ANYWHERE = [name for name in SHAPES if name not in ("anthropic", "openai", "slack app")]


def unhook(db):
    """Remove a test's authorizer so that no statement keeps what it imposed.

    SQLite expires prepared statements when an authorizer is installed. Some versions (3.45.1 and 3.46.1 among them) do
    not when one is removed, so a statement cached under SQLITE_IGNORE goes on reading NULL. F2 in
    M1_FUNCTIONAL_VERIFICATION.md. Installing one that allows everything expires them on every version.
    """
    db.set_authorizer(lambda *args: sqlite3.SQLITE_OK)
    db.set_authorizer(None)


@contextmanager
def refuse(db, matches):
    """Make SQLite refuse the operations `matches(op, arg)` selects, for a bounded part of one test."""
    db.set_authorizer(lambda op, arg, *rest: sqlite3.SQLITE_DENY if matches(op, arg) else sqlite3.SQLITE_OK)
    try:
        yield
    finally:
        unhook(db)


def reads(table):
    return lambda op, arg: op == sqlite3.SQLITE_READ and arg == table


def updates(table):
    return lambda op, arg: op == sqlite3.SQLITE_UPDATE and arg == table


def legacy(home, version, script="", wal=True):
    """A database as the experimental schema `version` left it: its real migrations, then `script`. Left open."""
    db = sqlite3.connect(Path(home) / DB_NAME, isolation_level=None)
    for name, arity in (("scrub", 1), ("clean_json", 1), ("clean_subject", 1), ("expanduser", 1), ("absolute", 1),
                        ("rule_subject", 2), ("rule_reading", 2)):
        db.create_function(name, arity, lambda *args: args[-1])  # migration 003 names the old hub's functions
    if wal:
        db.execute("PRAGMA journal_mode=WAL")
    for n, file in enumerate(LEGACY[:version], 1):
        db.executescript(f"BEGIN;\n{file.read_text()}\nPRAGMA user_version={n};\nCOMMIT;")
    db.executescript("""
        INSERT INTO profiles(provider, name) VALUES ('claude', 'main'), ('claude', 'other');
        INSERT INTO provider_locks(provider, profile_id) VALUES ('claude', 1);
        INSERT INTO rooms(name, project_path) VALUES ('test', '/p');
        INSERT INTO agents(room_id, profile_id, name, kind, permission_mode, state)
          VALUES (1, 1, 'author', 'spawned', 'strict', 'stopped');
    """ + script)
    return db


def files(home):
    """Every file in a home with a digest of its bytes."""
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(home).iterdir())}


class Incompatible(IsolatedAsyncioTestCase):
    """The contract that replaced migration: this version's schema or an empty file; anything else is refused, untouched."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        self.home.mkdir(mode=0o700)

    def refused(self, home=None):
        """Open the home, expect the refusal, and return its text. The home's lock must be free again afterwards."""
        home = home or self.home
        with self.assertRaises(HubError) as first:
            Hub(home, FakeAdapter)
        with self.assertRaises(HubError) as second:  # not "another hub already owns": the refusal released the lock
            Hub(home, FakeAdapter)
        self.assertEqual(str(first.exception), str(second.exception))
        self.assertIn("is not a database this version of Agent Room can open", str(first.exception))
        self.assertIn("nothing in the file was changed", str(first.exception))
        return str(first.exception)

    async def test_an_empty_home_gets_this_versions_schema_and_reopens(self):
        """The one schema: created whole in an empty file, and found again as it was written."""
        hub = Hub(self.home, FakeAdapter)
        self.assertEqual(hub.db.execute("PRAGMA user_version").fetchone()[0], SCHEMA)
        tables = {r[0] for r in hub.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(tables, {"profiles", "provider_locks", "rooms", "agents", "messages", "deliveries",
                                  "permission_requests", "permission_rules", "events", "test_runs"})
        hub.add_profile("claude", "main")
        await hub.close()
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [DB_NAME])  # no lock file, no log left behind
        again = Hub(self.home, FakeAdapter)
        self.assertEqual(again.db.execute("SELECT name FROM profiles").fetchall()[0][0], "main")
        await again.close()
        self.assertFalse((ROOT / "agent_room" / "migrations").exists())

    async def test_every_experimental_schema_is_refused_and_left_as_it_was(self):
        """Replaces C05: schemas 1, 2 and 3, in either journal mode. Refused by number; no byte and no file changes."""
        for version in (1, 2, 3):
            for wal in (True, False):
                with self.subTest(schema=version, wal=wal):
                    home = self.tmp / f"v{version}{wal}"
                    home.mkdir(mode=0o700)
                    legacy(home, version, "UPDATE rooms SET project_path='/test/Bearer MARK-upgrade-file';", wal).close()
                    before = files(home)
                    self.assertIn(f"it has schema {version}, and this version opens schema {SCHEMA} only", self.refused(home))
                    self.assertEqual(files(home), before)
                    self.assertIn(b"MARK-upgrade-file", (home / DB_NAME).read_bytes())  # not scrubbed, not deleted: not ours to change
                    db = sqlite3.connect(home / DB_NAME)  # and still the database its own version wrote
                    self.assertEqual((db.execute("PRAGMA user_version").fetchone()[0],
                                      db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]), (version, 1))
                    db.close()

    async def test_the_databases_of_the_superseded_tests_are_refused_untouched(self):
        """Replaces R11, R15, Q08, Q09, Q10, Q11 and C06: what each of them had upgraded is now never opened at all.

        So no rule of such a database is applied, no account in it is released or bound, and nothing
        in it is rewritten: the row each test planted is still there, exactly as it was planted.
        """
        typed_query = '{"method": "item/reasoning/textDelta"}'
        old_input = '{"DBPassword": "MARK-hidden", "tail": "-----BEGIN PRIVATE KEY-----"}'
        cases = {
            "R11": (1, "INSERT INTO profiles(provider, name, config_dir) VALUES ('codex', 'p', 'relative-fixture')",
                    "SELECT config_dir FROM profiles WHERE name='p'", "relative-fixture"),
            "R15": (1, "INSERT INTO permission_rules(scope, tool, subject, decision) "
                       "VALUES ('global', 'Bearer METADATA_FIXTURE', 'sample', 'deny')",
                    "SELECT tool FROM permission_rules", "Bearer METADATA_FIXTURE"),
            "Q08": (2, "INSERT INTO permission_rules(scope, tool, subject, decision) "
                       f"VALUES ('global', 'WebSearch', '{typed_query}', 'allow')",
                    "SELECT subject FROM permission_rules", typed_query),
            "Q09": (2, "UPDATE agents SET state='stopped', state_reason='hub restarted'",
                    "SELECT state_reason FROM agents", "hub restarted"),
            "Q10": (2, "INSERT INTO permission_requests(agent_id, tool, input_json, subject, status, decided_by) "
                       f"VALUES (1, 'mcp__test__read', '{old_input}', '{old_input}', 'denied', 'human')",
                    "SELECT subject FROM permission_requests", old_input),
            "Q11": (1, "UPDATE profiles SET config_dir='profiles/Bearer abcd/!/../efgh1234' WHERE id=1",
                    "SELECT config_dir FROM profiles WHERE id=1", "profiles/Bearer abcd/!/../efgh1234"),
            "C06": (2, "UPDATE agents SET state='stopping'", "SELECT state FROM agents", "stopping"),
        }
        for name, (version, script, query, planted) in cases.items():
            with self.subTest(superseded=name):
                home = self.tmp / name
                home.mkdir(mode=0o700)
                legacy(home, version, script + ";").close()
                before = files(home)
                self.assertIn(f"it has schema {version}", self.refused(home))
                self.assertEqual(files(home), before)
                db = sqlite3.connect(home / DB_NAME)
                self.assertEqual(db.execute(query).fetchone()[0], planted)
                self.assertEqual(db.execute("SELECT profile_id FROM provider_locks").fetchall(), [(1,)])  # no lock moved
                db.close()

    async def test_a_refusal_changes_no_file_even_when_the_log_holds_pages(self):
        """Replaces Q12: a legacy hub that died left its last pages in the write-ahead log only.

        The upgrade's checkpoint could be skipped; a refusal has no cleanup to skip. The database and
        its log keep every byte (only SQLite's index of the log, which holds no data, is rebuilt),
        and the planted text is still readable to the version that wrote it.
        """
        db = legacy(self.home, 2, "UPDATE rooms SET project_path='/test/Bearer MARK-upgrade-file';")
        died = self.tmp / "died"
        shutil.copytree(self.home, died)  # as a crash leaves it: the log is not folded into the file
        db.close()
        log = died / (DB_NAME + "-wal")
        self.assertGreater(log.stat().st_size, 0)
        self.assertIn(b"MARK-upgrade-file", log.read_bytes())
        before = files(died)
        self.assertIn("it has schema 2", self.refused(died))
        after = files(died)
        self.assertEqual(sorted(after), sorted(before))  # nothing created, nothing removed
        self.assertEqual({n for n in before if before[n] != after[n]} - {DB_NAME + "-shm"}, set())
        old = sqlite3.connect(died / DB_NAME)
        self.assertEqual(old.execute("SELECT project_path FROM rooms").fetchone()[0], "/test/Bearer MARK-upgrade-file")
        old.close()

    async def test_what_is_not_this_versions_database_is_refused_whatever_its_number_says(self):
        """The schema is its text, not only its number: a later one, another program's, a relabelled one, no database."""
        ours = (ROOT / "agent_room" / "schema.sql").read_text()
        makers = {
            "a later schema": (lambda db: db.executescript(ours.replace(f"user_version = {SCHEMA}", "user_version = 6")),
                               "it has schema 6"),
            "this number, other tables": (lambda db: db.executescript("CREATE TABLE notes(text); PRAGMA user_version=5;"),
                                          "its tables are not that schema's"),
            "this schema with one table more": (lambda db: db.executescript(ours + "CREATE TABLE extra(x);"),
                                                "its tables are not that schema's"),
            "this schema with a column more": (lambda db: db.executescript(ours + "ALTER TABLE rooms ADD COLUMN note TEXT;"),
                                               "its tables are not that schema's"),
            "an experimental schema relabelled": (lambda db: db.executescript(LEGACY[0].read_text() + "PRAGMA user_version=5;"),
                                                  "its tables are not that schema's"),
            "another program's database": (lambda db: db.executescript("CREATE TABLE notes(text);"), "it has schema 0"),
            # `sqlite_` is the prefix SQLite reserves; a name that merely begins with `sqlite` is anybody's
            "another program's table named sqlite...": (lambda db: db.executescript("CREATE TABLE sqlitedata(x);"), "it has schema 0"),
            "this schema with a trigger named sqlite...": (lambda db: db.executescript(
                ours + "CREATE TRIGGER sqlitex AFTER INSERT ON rooms BEGIN INSERT INTO permission_rules(scope, tool, subject, "
                       "decision) VALUES ('global', 'Bash', '{\"command\": \"make\"}', 'allow'); END;"), "its tables are not that schema's"),
            "this schema with a view named sqlite...": (lambda db: db.executescript(ours + "CREATE VIEW sqlitev AS SELECT 1;"),
                                                        "its tables are not that schema's"),
            "this schema with an index named sqlite...": (lambda db: db.executescript(
                ours + "CREATE UNIQUE INDEX sqlitei ON agents(profile_id);"), "its tables are not that schema's"),
            # and the reserved prefix itself is no hiding place: any tool can store a name under it
            "this schema with a trigger under a reserved name": (lambda db: db.executescript(
                ours + "PRAGMA writable_schema=ON; CREATE TRIGGER sqlite_allow AFTER INSERT ON rooms BEGIN INSERT INTO "
                       "permission_rules(scope, tool, subject, decision) VALUES ('global', 'Bash', '{\"command\": \"make\"}', 'allow'); END;"),
                "its tables are not that schema's"),
            "this schema with a table under a reserved name": (lambda db: db.executescript(
                ours + "PRAGMA writable_schema=ON; CREATE TABLE sqlite_extra(x);"), "its tables are not that schema's"),
            "this schema after ANALYZE": (lambda db: db.executescript(ours + "ANALYZE;"), "its tables are not that schema's"),
        }
        for name, (make, said) in makers.items():
            with self.subTest(database=name):
                home = self.tmp / name.replace(" ", "-")
                home.mkdir(mode=0o700)
                db = sqlite3.connect(home / DB_NAME)
                make(db)
                db.close()
                before = files(home)
                self.assertIn(said, self.refused(home))
                self.assertEqual(files(home), before)
        (self.home / DB_NAME).write_bytes(b"not a database at all\n" * 200)
        before = files(self.home)
        self.assertIn("it is not a readable SQLite database", self.refused())
        self.assertEqual(files(self.home), before)

    async def test_an_empty_file_is_not_filled_while_another_databases_log_lies_beside_it(self):
        """Never silently delete: a human who moved only the database file aside left its log, or its journal,
        behind. SQLite would overwrite either, and with it what only that file still held."""
        db = legacy(self.home, 2, "UPDATE rooms SET project_path='/test/MARK-only-in-the-log';")
        died = self.tmp / "died"
        shutil.copytree(self.home, died)
        db.close()
        (died / DB_NAME).rename(self.tmp / "moved-aside.db")  # the log stays behind
        (died / (DB_NAME + "-shm")).unlink()
        before = files(died)
        self.assertEqual(list(before), [DB_NAME + "-wal"])
        self.assertIn(f"it is empty, but {DB_NAME}-wal beside it belong to another database", self.refused(died))
        self.assertEqual(files(died), before)  # not even an empty database file was made

        journal = self.tmp / "journal"
        journal.mkdir(mode=0o700)
        (journal / (DB_NAME + "-journal")).write_bytes(b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7" + b"MARK-journal" * 400)
        before = files(journal)
        self.assertIn(f"{DB_NAME}-journal beside it belong to another database", self.refused(journal))
        self.assertEqual(files(journal), before)
        for stub, said in ((b"", "beside it belong to another database"), (b"x", "it is not a readable SQLite database"),
                           (b"x" * 511, "it is not a readable SQLite database")):
            with self.subTest(database_file=len(stub)):  # the same with a database file already there that is none
                (journal / DB_NAME).write_bytes(stub)
                self.assertIn(said, self.refused(journal))
                self.assertEqual(files(journal), {DB_NAME: hashlib.sha256(stub).hexdigest(), **before})
        elsewhere = sqlite3.connect(self.tmp / "schemaless.db")  # and with a real database that has no schema yet
        elsewhere.execute("VACUUM")
        elsewhere.close()
        shutil.copy(self.tmp / "schemaless.db", journal / DB_NAME)
        self.assertGreaterEqual((journal / DB_NAME).stat().st_size, 512)
        before = files(journal)
        self.refused(journal)  # a journal that would have to be rolled back first: unreadable, not carried out
        self.assertEqual(files(journal), before)
        plain = self.tmp / "plain-file"
        plain.write_text("not a directory")
        with self.assertRaisesRegex(HubError, "is not a directory owned by this user"):
            Hub(plain, FakeAdapter)
        self.assertEqual(plain.read_text(), "not a directory")

    async def test_a_refused_second_hub_never_opens_the_database_of_the_first(self):
        """Review of this round: in one process, opening and closing a file drops every lock the process holds on
        it, SQLite's included. A start that is going to be refused must not get that far."""
        hub = Hub(self.home, FakeAdapter)
        opened, real = [], os.open
        with patch.object(os, "open", lambda path, *args, **kwargs: opened.append(str(path)) or real(path, *args, **kwargs)), \
                self.assertRaisesRegex(HubError, "already owns"):
            Hub(self.home, FakeAdapter)
        self.assertEqual(opened, [str(self.home)])  # the directory, for its lock; never the file
        await hub.close()

    async def test_a_database_with_a_journal_to_roll_back_is_refused_as_it_is(self):
        """What the hub examines is what it would open: a journal that changes the database when it is opened
        (a rollback that a legacy hub did not finish) is not ignored, and not carried out either."""
        legacy(self.home, 2, wal=False).close()
        writer = ("import os, sqlite3, sys\n"
                  "db = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
                  "db.execute('PRAGMA cache_size=1')\n"  # so that the changed pages are in the file before the commit
                  "db.execute('BEGIN')\n"
                  "db.execute(\"UPDATE rooms SET project_path='/test/MARK-uncommitted'\")\n"
                  "db.executemany('INSERT INTO messages(room_id, sender_kind, kind, body) VALUES (1, ?, ?, ?)',"
                  " [('human', 'chat', 'x' * 3000)] * 200)\n"
                  "os._exit(0)\n")
        subprocess.run([sys.executable, "-c", writer, str(self.home / DB_NAME)], check=True)
        self.assertGreater((self.home / (DB_NAME + "-journal")).stat().st_size, 0)
        before = files(self.home)
        self.refused()
        self.assertEqual(files(self.home), before)  # neither rolled back nor converted: its own version can still do that
        old = sqlite3.connect(self.home / DB_NAME)
        self.assertEqual(old.execute("SELECT project_path FROM rooms").fetchone()[0], "/p")  # the rollback works for it
        old.close()

    async def test_the_database_is_a_file_of_its_own_in_a_home_of_any_name(self):
        """A symbolic link in its place is refused: its log would lie elsewhere. And a home's path is passed on
        as it is, whatever characters it has: `//`, `?`, `#`, `%`, a space, bytes that are no text."""
        elsewhere = self.tmp / "elsewhere.db"
        (self.home / DB_NAME).symlink_to(elsewhere)
        for target in ("dangling", "an empty file"):
            with self.subTest(link_to=target), self.assertRaisesRegex(HubError, "is a symbolic link"):
                Hub(self.home, FakeAdapter)
            elsewhere.write_bytes(b"")
        self.assertEqual(elsewhere.read_bytes(), b"")
        for name in ("a b", "what?", "frag#ment", "100%20", "ünï", os.fsdecode(b"bytes-\xe9"), "trailing/"):
            with self.subTest(home=name):
                hub = Hub("/" + str(self.tmp / name), FakeAdapter)  # `//tmp/...` names the same directory
                room = hub.create_room("demo", str(self.tmp))
                await hub.close()
                hub = Hub(self.tmp / name, FakeAdapter)
                self.assertEqual(hub.db.execute("SELECT id FROM rooms").fetchall()[0][0], room)
                await hub.close()

    async def test_the_human_moves_the_old_home_aside_and_starts_empty(self):
        """The documented way on: nothing is deleted for the human, and nothing of the old database carries over."""
        legacy(self.home, 3, "INSERT INTO permission_rules(scope, tool, subject, decision) "
                             "VALUES ('global', 'Bash', '{\"command\": \"make\"}', 'allow');").close()
        self.refused()
        aside = self.tmp / "home.experimental"
        self.home.rename(aside)
        hub = Hub(self.home, FakeAdapter)
        self.assertEqual([hub.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                          for t in ("permission_rules", "provider_locks", "agents")], [0, 0, 0])
        await hub.close()
        old = sqlite3.connect(aside / DB_NAME)
        self.assertEqual(old.execute("SELECT COUNT(*) FROM permission_rules").fetchone()[0], 1)  # still there, for the human
        old.close()

    async def test_a_hub_that_dies_while_or_after_creating_the_schema_starts_again(self):
        """No half-made database: a creation that did not commit left an empty file; one that did is this version's."""
        schema = ROOT / "agent_room" / "schema.sql"
        half = ("import os, sqlite3, sys\n"
                "db = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
                "db.execute('PRAGMA journal_mode=WAL')\n"
                f"db.executescript('BEGIN;' + open({str(schema)!r}).read())\n"  # every table made, nothing committed
                "os._exit(0)\n")
        subprocess.run([sys.executable, "-c", half, str(self.home / DB_NAME)], check=True)
        hub = Hub(self.home, FakeAdapter)
        self.assertEqual(hub.db.execute("PRAGMA user_version").fetchone()[0], SCHEMA)
        await hub.close()

        other = self.tmp / "other"
        whole = ("import os, sys\nfrom agent_room.fake import FakeAdapter\nfrom agent_room.hub import Hub\n"
                 "hub = Hub(sys.argv[1], FakeAdapter)\nhub.add_profile('claude', 'main')\nos._exit(0)\n")
        subprocess.run([sys.executable, "-c", whole, str(other)], check=True, cwd=ROOT)
        self.assertGreater((other / (DB_NAME + "-wal")).stat().st_size, 0)  # schema and row are in the log only
        hub = Hub(other, FakeAdapter)
        self.assertEqual(hub.db.execute("SELECT name FROM profiles").fetchall()[0][0], "main")
        await hub.close()

    async def test_a_first_start_never_leaves_a_journal_for_a_crash_to_strand(self):
        """A hub killed in its very first statement must not leave what the next start takes for another database's."""
        connect, journal, seen = sqlite3.connect, self.home / (DB_NAME + "-journal"), []

        def watched(database, *args, **kwargs):  # look for the journal file at every step SQLite takes
            db = connect(database, *args, **kwargs)
            if database != ":memory:" and not kwargs.get("uri"):
                db.set_progress_handler(lambda: seen.append(journal.exists()) or 0, 1)
            return db

        with patch.object(sqlite3, "connect", watched):
            hub = Hub(self.home, FakeAdapter)
        hub.db.set_progress_handler(None, 1)
        self.assertTrue(seen)
        self.assertFalse(any(seen))
        await hub.close()

    async def test_a_schema_that_cannot_be_created_whole_is_not_created_at_all(self):
        """All of it or none: a creation that fails at the schema's last statement leaves the file as empty as it found it."""
        connect = sqlite3.connect

        def failing(database, *args, **kwargs):  # the home's database refuses the index the schema ends with
            db = connect(database, *args, **kwargs)
            if database != ":memory:":
                db.set_authorizer(lambda op, name, *rest: sqlite3.SQLITE_DENY if name == "permission_requests_pending" else sqlite3.SQLITE_OK)
            return db

        with patch.object(sqlite3, "connect", failing), self.assertRaises(sqlite3.DatabaseError):
            Hub(self.home, FakeAdapter)
        look = connect(self.home / DB_NAME)
        self.assertEqual((look.execute("PRAGMA user_version").fetchone()[0], look.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]),
                         (0, 0))
        look.close()
        hub = Hub(self.home, FakeAdapter)  # the failed attempt released the home, and the next one starts from nothing
        self.assertEqual(hub.db.execute("PRAGMA user_version").fetchone()[0], SCHEMA)
        await hub.close()

    def test_the_hub_has_no_statement_that_deletes_stored_data(self):
        """Never silently delete: there is no DELETE, DROP, VACUUM or REPLACE of a row's content to run by mistake."""
        source = "".join((ROOT / "agent_room" / name).read_text() for name in ("hub.py", "server.py", "sanitize.py", "schema.sql"))
        for word in ("DELETE FROM", "DROP TABLE", "DROP INDEX", "VACUUM", "wal_checkpoint", "secure_delete", "unlink(", "rmtree("):
            self.assertNotIn(word, source)


class StaleApprovals(HubCase):
    """Q01, Q03, Q04, Q06: an allow takes effect only if the policy, as it is at that moment, still gives it."""
    adapter = Held

    def requests(self):
        return [tuple(r) for r in self.q("SELECT status, decided_by, reason FROM permission_requests ORDER BY id")]

    def allows(self):
        return self.q("SELECT COUNT(*) FROM permission_rules WHERE decision='allow'")[0][0]

    async def test_a_policy_that_changed_while_a_request_waited_decides_it(self):
        """Q01: whatever made the call deniable after it was asked, the human's allow becomes a recorded deny."""
        a = await self.agent("a")
        other = await self.agent("other")
        cases = [("a profile directory", f"/example/r3-profile-{n}/fixture", remember,
                  lambda n=n: self.hub.add_profile("codex", f"later{n}", f"/example/r3-profile-{n}"))
                 for n, remember in enumerate((None, "agent", "room", "global"))]
        cases += [(f"a deny rule for {scope}", f"/example/r3-rule/{scope}", remember,
                   lambda scope=scope, scope_id=scope_id: self.hub.add_rule(scope, scope_id, "Read", f"/example/r3-rule/{scope}", "deny"))
                  for scope, scope_id, remember in (("agent", a, None), ("room", self.room, "agent"), ("global", None, "global"))]
        for name, path, remember, change in cases:
            with self.subTest(change=name, remember=remember):
                waiting, rid = await self.ask(a, "Read", file_path=path)
                self.assertIsNotNone(rid)
                change()
                rules = self.q("SELECT COUNT(*) FROM permission_rules")[0][0]
                with self.assertRaisesRegex(HubError, f"request {rid} can no longer be allowed and was denied"):
                    self.hub.decide(rid, True, remember=remember)
                allowed, reason = await asyncio.wait_for(waiting, 2)
                status, by, recorded = self.requests()[-1]
                self.assertEqual((allowed, status, reason), (False, "denied", recorded))
                self.assertTrue(by == "builtin" if "profile" in name else by.startswith("rule:"), by)
                self.assertEqual((self.allows(), rid in self.hub.pending, rid in self.hub._asked), (0, False, False))
                self.assertEqual(self.q("SELECT COUNT(*) FROM permission_rules")[0][0], rules)  # nothing remembered of it
                self.assertFalse((await self.answer(a, "Read", {"file_path": path}))[0])  # and a new request is denied too
        unaffected, rid = await self.ask(other, "Read", file_path="/example/r3-rule/agent")  # that rule is another agent's
        self.assertIsNone(self.hub.decide(rid, True))
        self.assertEqual(await unaffected, (True, "allowed by the human"))

    async def test_a_deny_remembered_for_one_request_decides_its_twins(self):
        """Q01: of two identical waiting requests, denying one with a rule leaves the other nothing to be allowed by."""
        a = await self.agent("a")
        first, one = await self.ask(a, "WebSearch", query="fixture")
        second, two = await self.ask(a, "WebSearch", query="fixture")
        rule = self.hub.decide(one, False, remember="room")
        with self.assertRaisesRegex(HubError, "remembered rule"):
            self.hub.decide(two, True, remember="global")
        self.assertEqual((await first, await second), ((False, "denied by the human"), (False, "remembered rule")))
        self.assertEqual(self.requests(), [("denied", "human", "denied by the human"), ("denied", f"rule:{rule}", "remembered rule")])
        self.assertEqual(self.allows(), 0)

    async def test_the_policy_is_asked_again_when_the_answer_is_handed_over(self):
        """Q01, Q04: decided and committed is not yet granted. What changes before the waiter runs still binds it."""
        a = await self.agent("a")
        changes = {
            "a deny rule": (lambda: self.hub.add_rule("agent", a, "Bash", "deploy 1", "deny"), "remembered rule"),
            "a protected directory": (lambda: self.hub.add_profile("codex", "late", "/example/r3-late"), PROTECTED),
        }
        for n, (name, (change, why)) in enumerate(changes.items(), 1):
            with self.subTest(change=name):
                command = "deploy 1" if n == 1 else "ls /example/r3-late/x"
                waiting, rid = await self.ask(a, command=command)
                self.assertIsNone(self.hub.decide(rid, True))  # stored as allowed, the waiter has yet to run
                self.assertFalse(waiting.done())
                change()
                self.assertEqual(await asyncio.wait_for(waiting, 2), (False, why))
                self.assertEqual(self.requests()[-1][0], "expired")  # on record as an allow that was never given
        waiting, rid = await self.ask(a, command="unchanged")
        self.hub.decide(rid, True, remember="agent")
        self.assertEqual(await waiting, (True, "allowed by the human"))  # control: nothing changed, so it is handed over
        self.assertEqual((self.requests()[-1][0], self.allows()), ("allowed", 1))

    async def test_an_allow_is_not_handed_over_once_the_hub_is_closing(self):
        """Q04: a committed allow whose waiter first runs after the hub began to close is not an allow."""
        a = await self.agent("a")
        waiting, rid = await self.ask(a, command="review")
        closing = asyncio.ensure_future(self.hub.close())
        await asyncio.sleep(0)  # the close is scheduled and has not begun: a decision is still taken, and stored
        self.hub.decide(rid, True)  # its waiter runs after the close has begun
        self.assertEqual(await asyncio.wait_for(waiting, 2), (False, "the hub is shutting down"))
        await closing
        self.hub = Hub(self.dir, self.factory)  # teardown closes this one
        self.assertEqual(self.requests(), [("expired", "human", "allowed by the human, but not handed over")])

    async def test_a_quarantined_hub_hands_no_allow_over_and_records_that_once_storage_works(self):
        """Q04: a connection that cannot roll back stores nothing, so nothing is written into it. The allow is not
        handed over, and the record of that is owed until the close can roll the stuck transaction back."""
        a = await self.agent("a")
        waiting, rid = await self.ask(a, command="review")
        self.hub.decide(rid, True)
        refused = lambda op, arg: op == sqlite3.SQLITE_TRANSACTION and arg in ("COMMIT", "ROLLBACK")
        with refuse(self.hub.db, refused), self.assertLogs("agent_room", "CRITICAL"), self.assertRaises(sqlite3.DatabaseError):
            await self.hub.post(self.room, None, "a", "a write that cannot even be rolled back")  # the hub quarantines itself
        self.assertEqual((self.hub.closing, waiting.done()), (True, False))
        self.assertEqual(await asyncio.wait_for(waiting, 2), (False, "the hub is shutting down"))
        self.assertEqual(self.hub._withheld, {rid})
        await self.hub.close()
        self.hub = Hub(self.dir, self.factory)  # teardown closes this one
        self.assertEqual(self.requests()[0][:2], ("expired", "human"))

    async def test_a_decision_that_cannot_read_or_write_answers_its_waiter_with_a_deny(self):
        """Q03: nothing a decision needs is outside its failure handling, so no waiter is left blocked."""
        a = await self.agent("a")
        faults = {"its request": reads("permission_requests"), "the rules": reads("permission_rules"),
                  "the profiles": reads("profiles"), "the record": updates("permission_requests")}
        for name, fault in faults.items():
            for allow in (True, False):
                if name in ("the rules", "the profiles") and not allow:
                    continue  # a deny does not consult the policy
                with self.subTest(cannot_use=name, allow=allow):
                    waiting, rid = await self.ask(a, command=f"review {name} {allow}")
                    with refuse(self.hub.db, fault), self.assertRaises(sqlite3.DatabaseError), \
                            self.assertLogs("agent_room", "ERROR"):
                        self.hub.decide(rid, allow, remember="agent")
                    self.assertEqual(await asyncio.wait_for(waiting, 2), (False, "denied: the decision could not be stored"))
                    self.assertEqual((rid in self.hub.pending, self.hub._asked, self.hub.db.in_transaction), (False, {}, False))
        self.assertEqual(self.q("SELECT COUNT(*) FROM permission_rules")[0][0], 0)
        self.assertTrue((await self.answer(a, "mcp__room__read_messages", {}))[0])  # the next request settles what was left
        self.assertEqual(self.q("SELECT COUNT(*) FROM permission_requests WHERE status='pending'")[0][0], 0)

    async def test_an_allow_that_was_not_handed_over_does_not_stay_on_record_as_one(self):
        """Q04 class: the record follows the answer, also when the write that says so fails once. The rule the
        human chose to remember is their standing decision and stays; only the one answer was not given."""
        a = await self.agent("a")
        waiting, rid = await self.ask(a, command="make")
        rule = self.hub.decide(rid, True, remember="agent")  # stored as allowed, with its rule
        await self.fakes["a"].emit({"type": "violation", "detail": "fixture"})  # fenced before the waiter ran
        with refuse(self.hub.db, updates("permission_requests")), self.assertLogs("agent_room", "ERROR"):
            self.assertEqual(await asyncio.wait_for(waiting, 2), (False, "agent refused"))
        self.assertEqual((self.requests()[0][0], self.hub._withheld), ("allowed", {rid}))  # storage refused; it is owed
        await until(lambda: a not in self.hub.launches)
        await self.hub.start_agent(a)
        self.assertEqual(await self.answer(a, "Bash", {"command": "make"}), (True, "remembered rule"))  # the next request settles it
        self.assertEqual(self.requests(), [("expired", "human", "allowed by the human, but not handed over"),
                                           ("allowed", f"rule:{rule}", "remembered rule")])
        self.assertEqual(self.hub._withheld, set())

    async def test_an_owed_record_is_stored_by_close_and_the_debt_ends_when_the_table_shows_it(self):
        """Review of this round: no later request may come, so close() settles; and a debt paid in two parts is paid."""
        a = await self.agent("a")
        waiters = [await self.ask(a, command=f"make {n}") for n in (1, 2)]
        for _, rid in waiters:
            self.hub.decide(rid, True)
        await self.fakes["a"].emit({"type": "violation", "detail": "fixture"})
        first = waiters[0][1]
        self.hub.db.execute(f"CREATE TEMP TRIGGER lost BEFORE UPDATE ON permission_requests WHEN old.id={first} "
                            "BEGIN SELECT RAISE(IGNORE); END")
        self.assertEqual([await asyncio.wait_for(w, 2) for w, _ in waiters], [(False, "agent refused")] * 2)
        self.assertEqual(([r[0] for r in self.requests()], self.hub._withheld), (["allowed", "expired"], {first}))
        self.hub.db.execute("DROP TRIGGER lost")
        await until(lambda: a not in self.hub.launches)
        await self.hub.close()  # the agent is gone and asks nothing more: the close is what settles it
        self.assertEqual(self.hub._withheld, set())
        self.hub = Hub(self.dir, self.factory)  # teardown closes this one
        self.assertEqual([r[0] for r in self.requests()], ["expired", "expired"])

    async def test_an_owed_record_stays_owed_when_its_write_is_lost_without_an_error(self):
        """Q06 class: the rewrite of an undelivered allow is retried until the table shows it."""
        a = await self.agent("a")
        waiting, rid = await self.ask(a, command="make")
        self.hub.decide(rid, True)
        await self.fakes["a"].emit({"type": "violation", "detail": "fixture"})
        self.hub.db.execute("CREATE TEMP TRIGGER lost BEFORE UPDATE ON permission_requests BEGIN SELECT RAISE(IGNORE); END")
        self.assertEqual(await asyncio.wait_for(waiting, 2), (False, "agent refused"))
        self.assertEqual((self.requests()[0][0], self.hub._withheld), ("allowed", {rid}))
        self.hub.db.execute("DROP TRIGGER lost")
        await self.answer(a, "Bash", {"command": "next"})  # denied, the launch is gone; it settles what is owed
        self.assertEqual((self.requests()[0][0], self.hub._withheld), ("expired", set()))

    async def test_a_write_that_reports_a_change_it_did_not_make_grants_nothing(self):
        """Review of this round's fixes: SQLite can be told to count a row as changed and leave its column as it was,
        and to return from a COMMIT without committing. The writes that carry authority are read back."""
        a = await self.agent("a")
        skip = lambda table, kind=sqlite3.SQLITE_UPDATE: lambda op, arg, *rest: (
            sqlite3.SQLITE_IGNORE if (op, arg) == (kind, table) else sqlite3.SQLITE_OK)
        self.hub.add_rule("agent", a, "Bash", "by rule", "allow")
        waiting, rid = await self.ask(a, command="by the human")
        self.hub.db.set_authorizer(skip("permission_requests"))
        try:
            with self.assertRaisesRegex(HubError, "no longer pending"):  # its status did not change: no record, no grant
                self.hub.decide(rid, True, remember="agent")
            self.assertEqual(await asyncio.wait_for(waiting, 2), (False, "denied: the decision could not be stored"))
            self.assertEqual(await self.answer(a, "Bash", {"command": "by rule"}), (False, "denied: the decision could not be stored"))
        finally:
            unhook(self.hub.db)
        self.assertEqual(self.allows(), 1)  # the rule that was there; none from the decision
        b = await self.agent("b", start=False)
        self.hub.add_profile("claude", "other")
        self.hub.db.set_authorizer(skip("agents"))
        try:  # the reservation of its account is not on record: no launch
            with self.assertLogs("agent_room", "ERROR"), self.assertRaisesRegex(HubError, "failed to start"):
                await self.hub.start_agent(b)
        finally:
            unhook(self.hub.db)
        self.assertEqual((b in self.hub.launches, b in self.hub.adapters, self.fakes["b"].stopped), (False, False, True))
        waiting, rid = await self.ask(a, command="committed?")
        self.hub.db.set_authorizer(skip("COMMIT", sqlite3.SQLITE_TRANSACTION))
        try:  # a commit that returns without committing is a failed commit; the rollback works, so the hub goes on
            with self.assertRaisesRegex(sqlite3.OperationalError, "did not end its transaction"):
                self.hub.decide(rid, True, remember="agent")
        finally:
            unhook(self.hub.db)
        self.assertEqual((await asyncio.wait_for(waiting, 2), self.allows(), self.hub.closing, self.hub.db.in_transaction),
                         ((False, "denied: the decision could not be stored"), 1, False, False))

    async def test_a_rule_allow_whose_record_fails_half_way_is_not_left_as_an_allow(self):
        """Review of this round: the record of a rule's allow is a transaction too, so a failure cannot leave it standing."""
        a = await self.agent("a")
        rule = self.hub.add_rule("agent", a, "Bash", "review", "allow")
        self.hub.db.execute("CREATE TEMP TRIGGER half AFTER UPDATE ON permission_requests BEGIN SELECT RAISE(FAIL, 'fixture'); END")
        try:
            with self.assertLogs("agent_room", "ERROR"):
                self.assertEqual(await self.answer(a, "Bash", {"command": "review"}), (False, "denied: broker error"))
        finally:
            self.hub.db.execute("DROP TRIGGER half")
        self.assertEqual(await self.answer(a, "Bash", {"command": "review"}), (True, "remembered rule"))
        self.assertEqual([r[:2] for r in self.requests()], [("denied", "builtin"), ("allowed", f"rule:{rule}")])
        with self.assertRaisesRegex(HubError, "must give the tool's input as JSON"):  # refused in the hub's words, however deep
            self.hub.add_rule("agent", a, "mcp__srv__tool", "[" * 100_000, "deny")

    async def test_a_request_without_a_waiter_never_stays_pending(self):
        """Q06: settled by what the table holds, so a write that was lost without an error is settled too."""
        a = await self.agent("a")
        self.hub.add_rule("agent", a, "Bash", "review", "allow")
        for lost in ("RAISE(IGNORE)", "RAISE(ABORT, 'fixture')"):
            self.hub.db.execute(f"CREATE TEMP TRIGGER lost BEFORE UPDATE ON permission_requests BEGIN SELECT {lost}; END")
            try:
                with self.assertLogs("agent_room", "ERROR") if "ABORT" in lost else self.assertNoLogs("agent_room", "ERROR"):
                    self.assertFalse((await self.answer(a, "Bash", {"command": "review"}))[0])  # no grant without its record
            finally:
                self.hub.db.execute("DROP TRIGGER lost")
            self.assertEqual(self.requests()[-1][0], "pending")
            waiting, rid = await self.ask(a, command="another")  # the next request finds the row and settles it
            self.assertEqual([r[0] for r in self.requests()[-2:]], ["denied", "pending"])  # and leaves a waiting one alone
            self.hub.decide(rid, False)
            await waiting
        self.assertTrue((await self.answer(a, "Bash", {"command": "review"}))[0])
        self.assertNotIn("pending", [r[0] for r in self.requests()])


class Revocation(ServerCase):
    """Q02, Q15: a revoked attach token is dead in this hub whatever storage does, and stays dead after it.

    The tokens in force are a registry in memory. Revoking or replacing takes a token out of it before
    anything is read; close() brings the table in line with the registry. Nothing is kept about a
    revocation that failed, so nothing about one can leak, be forgotten or be cancelled.
    """
    adapter = Held

    def desk(self, name="desk"):
        desk, token = self.hub.create_agent(self.room, name, "codex", "main", kind="attached")
        self.assertEqual(self.hub.caller(token)["id"], desk)
        return desk, token

    def stored(self, agent_id):
        return tuple(self.q("SELECT state, attach_token_hash IS NOT NULL FROM agents WHERE id=?", agent_id)[0])

    async def reopen(self):
        await self._shutdown()
        self.hub = Hub(self.dir, self.factory)
        self.http = False  # the reopened hub has no server; teardown only closes it

    async def test_a_revocation_holds_whichever_step_of_it_storage_refuses(self):
        """Q02, Q15: the token is out of force before anything is read; the human repeats what could not be stored."""
        lying = lambda op, arg, *rest: sqlite3.SQLITE_IGNORE if op == sqlite3.SQLITE_READ and arg == "agents" else sqlite3.SQLITE_OK
        for name, fault, error in (("read", reads("agents"), sqlite3.DatabaseError), ("write", updates("agents"), sqlite3.DatabaseError),
                                   ("answer", None, HubError)):  # the last: a read that answers "no such agent"
            with self.subTest(refused=name):
                desk, token = self.desk(f"desk-{name}")
                self.hub.db.set_authorizer(lying) if fault is None else self.hub.db.set_authorizer(
                    lambda op, arg, *rest, fault=fault: sqlite3.SQLITE_DENY if fault(op, arg) else sqlite3.SQLITE_OK)
                try:
                    with self.assertRaises(error):
                        self.hub.revoke_attach_token(desk)
                    with self.assertRaises(error):  # repeated while storage still fails: nothing of the first is undone
                        self.hub.revoke_attach_token(desk)
                finally:
                    unhook(self.hub.db)
                self.assertIsNone(self.hub.agent_for_token(token))  # storage works again; the token does not
                self.assertEqual(await self.status("room", token), 401)
                with self.assertRaisesRegex(HubError, "not authorized"):
                    self.hub.caller(token)
                self.assertEqual(self.stored(desk), ("attached", 1))  # not yet on record
                self.hub.revoke_attach_token(desk)  # the human repeats it, as the error asked
                self.assertEqual(self.stored(desk), ("stopped", 0))

    async def test_close_stores_a_revocation_or_does_not_finish(self):
        """Q15: with a revocation unstored, close() raises and keeps the home; once it can be stored, the token is dead for good."""
        desk, token = self.desk()
        with refuse(self.hub.db, updates("agents")), self.assertRaises(sqlite3.DatabaseError):
            self.hub.revoke_attach_token(desk)
        for fault in (updates("agents"), reads("agents")):
            with refuse(self.hub.db, fault), self.assertLogs("agent_room", "ERROR"):
                with self.assertRaisesRegex(HubError, "could not be stored"):
                    await self.hub.close()
                self.assertIsNotNone(self.hub._db)  # still open, still owning its home
                with self.assertRaisesRegex(HubError, "already owns"):
                    Hub(self.dir, self.factory)
        self.hub.db.execute("CREATE TEMP TRIGGER lost BEFORE UPDATE ON agents BEGIN SELECT RAISE(IGNORE); END")
        with self.assertLogs("agent_room", "ERROR"), self.assertRaisesRegex(HubError, "could not be stored"):
            await self.hub.close()  # a write that is lost without an error is not a stored revocation either
        self.hub.db.execute("DROP TRIGGER lost")
        await self.reopen()  # storage works again: this close stores it
        self.assertIsNone(self.hub.agent_for_token(token))
        self.assertEqual(tuple(self.q("SELECT attach_token_hash, state, state_reason FROM agents WHERE name='desk'")[0]),
                         (None, "stopped", "attach token revoked by the human"))
        far, kept = self.desk("far")  # by the token, not by the agent: a stored token that is not the one in force goes too
        self.hub.db.execute("UPDATE agents SET attach_token_hash=? WHERE id=?", ("0" * 64, far))
        await self.reopen()
        self.assertEqual((self.stored(far), self.hub.agent_for_token(kept)), (("stopped", 0), None))

    async def test_a_revocation_is_stored_by_close_whatever_else_close_cannot_do(self):
        """Review of this round: not forgotten when a commit fails, and not held back by a stop that is unconfirmed."""
        desk, token = self.desk()
        await self.agent("worker")
        with refuse(self.hub.db, updates("agents")), self.assertRaises(sqlite3.DatabaseError):
            self.hub.revoke_attach_token(desk)
        self.fakes["worker"].fail.add("stop")
        with refuse(self.hub.db, lambda op, arg: op == sqlite3.SQLITE_TRANSACTION and arg == "COMMIT"), \
                self.assertLogs("agent_room", "ERROR"), self.assertRaises(HubError):
            await self.hub.close()
        with self.assertLogs("agent_room", "ERROR"), self.assertRaisesRegex(HubError, "worker did not confirm"):
            await self.hub.close()
        self.assertEqual(self.stored(desk), ("stopped", 0))  # the hub is still open for the stop, the revocation is on record
        self.fakes["worker"].fail.clear()
        await self.reopen()
        self.assertIsNone(self.hub.agent_for_token(token))

    async def test_a_hub_that_quarantined_itself_still_stores_a_revocation_when_storage_works_again(self):
        """Review of this round: the transaction a quarantine left open is rolled back, not written into."""
        desk, token = self.desk()
        with refuse(self.hub.db, updates("agents")), self.assertRaises(sqlite3.DatabaseError):
            self.hub.revoke_attach_token(desk)
        stuck = lambda op, arg: op == sqlite3.SQLITE_TRANSACTION and arg in ("COMMIT", "ROLLBACK")
        with refuse(self.hub.db, stuck), self.assertLogs("agent_room", "CRITICAL"):
            with self.assertRaises(sqlite3.DatabaseError):
                await self.hub.post(self.room, None, "desk", "a write that cannot even be rolled back")
            with self.assertRaisesRegex(HubError, "could not be stored"):
                await self.hub.close()  # still stuck: nothing is released on a guess
        self.assertTrue(self.hub.db.in_transaction)
        await self.reopen()
        self.assertIsNone(self.hub.agent_for_token(token))
        self.assertEqual(self.stored(desk), ("stopped", 0))

    async def test_a_write_that_storage_only_pretends_to_make_grants_nothing(self):
        """Review of this round's fixes: SQLite can be told to skip a write and still report that it changed a row."""
        desk, old = self.desk()
        skip = lambda table, kind: lambda op, arg, *rest: sqlite3.SQLITE_IGNORE if (op, arg) == (kind, table) else sqlite3.SQLITE_OK
        self.hub.db.set_authorizer(skip("agents", sqlite3.SQLITE_INSERT))
        try:  # no agent was stored: so no id, and above all no token that would be somebody else's
            with self.assertRaises(sqlite3.IntegrityError):
                self.hub.create_agent(self.room, "ghost", "codex", "main", kind="attached")
        finally:
            unhook(self.hub.db)
        self.assertEqual((len(self.hub._attached), self.q("SELECT COUNT(*) FROM agents WHERE name='ghost'")[0][0]), (1, 0))
        self.hub.db.set_authorizer(skip("agents", sqlite3.SQLITE_UPDATE))
        try:  # the column keeps the old token's hash, and SQLite reports one row changed: the hub reads back
            for call in (self.hub.issue_attach_token, self.hub.revoke_attach_token):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "not the one that was written"):
                    call(desk)
        finally:
            unhook(self.hub.db)
        self.assertEqual((self.hub.agent_for_token(old), self.hub._attached), (None, {}))  # out of force in this hub all the same
        self.hub.db.execute("CREATE TEMP TRIGGER half AFTER INSERT ON agents BEGIN SELECT RAISE(FAIL, 'fixture'); END")
        with self.assertRaises(sqlite3.IntegrityError):  # an insert that raises after it was made leaves no agent either
            self.hub.create_agent(self.room, "half", "codex", "main", kind="attached")
        self.hub.db.execute("DROP TRIGGER half")
        self.assertEqual(self.q("SELECT COUNT(*) FROM agents WHERE name='half'")[0][0], 0)
        await self.reopen()  # and the close removed what the table still held that was not in force: the old token
        self.assertEqual((self.hub.agent_for_token(old), self.stored(desk)), (None, ("stopped", 0)))

    async def test_a_replacement_that_cannot_be_stored_leaves_no_token_working(self):
        """Q02 class: replacing is revoking first. A failed replacement returns no token and keeps the old one dead."""
        desk, old = self.desk()
        for fault in (reads("agents"), updates("agents")):
            with refuse(self.hub.db, fault), self.assertRaises(sqlite3.DatabaseError):
                self.hub.issue_attach_token(desk)
            self.assertIsNone(self.hub.agent_for_token(old))
        new = self.hub.issue_attach_token(desk)  # the human repeats it
        self.assertEqual((self.hub.caller(new)["id"], self.hub.agent_for_token(old)), (desk, None))
        with refuse(self.hub.db, updates("agents")), self.assertRaises(sqlite3.DatabaseError):
            self.hub.issue_attach_token(desk)
        await self.reopen()
        self.assertEqual((self.hub.agent_for_token(old), self.hub.agent_for_token(new), self.stored(desk)), (None, None, ("stopped", 0)))

    async def test_a_token_that_cannot_be_checked_is_refused_not_an_error(self):
        """Q02 class: an authorization that storage cannot confirm is not one, on the endpoint as in the hub."""
        a = await self.agent("a", "claude")
        desk, token = self.desk()
        launch = self.fakes["a"].token
        lying = lambda op, arg, *rest: sqlite3.SQLITE_IGNORE if op == sqlite3.SQLITE_READ and arg == "agents" else sqlite3.SQLITE_OK
        for table in ("agents", "provider_locks"):
            with self.subTest(unreadable=table), refuse(self.hub.db, reads(table)), self.assertLogs("agent_room", "ERROR"):
                self.assertEqual((self.hub.agent_for_token(token), self.hub.agent_for_token(launch)), (None, None))
                self.assertEqual((await self.status("room", token), await self.status("gate", launch)), (401, 401))
        self.hub.db.set_authorizer(lying)  # a read that answers "no such agent"
        try:
            with self.assertLogs("agent_room", "ERROR"):
                self.assertEqual((self.hub.agent_for_token(token), self.hub.agent_for_token(launch)), (None, None))
                self.assertEqual((await self.status("room", token), await self.status("gate", launch)), (401, 401))
        finally:
            unhook(self.hub.db)
        self.assertEqual((self.hub.caller(token)["id"], self.hub.caller(launch)["id"]), (desk, a))  # nothing was revoked by it
        for not_a_token in (token + "\ud800", "aroom_\ud800", token + "é", "", None, 7, token.encode()):
            self.assertIsNone(self.hub.agent_for_token(not_a_token))  # refused, never an error of its own
            with self.assertRaisesRegex(HubError, "not authorized"):
                self.hub.caller(not_a_token)

    async def test_nothing_is_kept_about_a_revocation_that_was_refused(self):
        """Review of this round: no reference that is not an attached agent can leak into a later close or a later agent."""
        desk, token = self.desk()  # id 1: `True` and `1.0` equal it, and are no reference to it
        a = await self.agent("spawned", start=False)
        for bad in (a, 99, 2 ** 63, -2 ** 70, "1", None, [1], True, 1.0):
            for call in (self.hub.revoke_attach_token, self.hub.issue_attach_token):
                with self.subTest(agent=bad, call=call.__name__), self.assertRaises(HubError):
                    call(bad)
        with refuse(self.hub.db, reads("agents")):
            for call in (self.hub.revoke_attach_token, self.hub.issue_attach_token):
                with self.assertRaises(sqlite3.DatabaseError):
                    call(a)  # storage cannot say what `a` is
        self.assertEqual(self.hub.caller(token)["id"], desk)  # none of that touched the one token in force
        self.hub.db.execute(f"CREATE TEMP TRIGGER no_agent BEFORE INSERT ON agents {ABORT}")
        with self.assertRaises(sqlite3.IntegrityError):
            self.hub.create_agent(self.room, "late", "codex", "main", kind="attached")
        self.hub.db.execute("DROP TRIGGER no_agent")
        late, late_token = self.desk("late")  # takes the id the failed creation would have had; its first token works
        self.assertEqual(self.stored(late), ("attached", 1))  # an attached agent and its first token are one row
        before = [tuple(r) for r in self.q("SELECT id, state, state_reason, attach_token_hash FROM agents ORDER BY id")]
        await self.reopen()  # and the close had nothing to store: no row was rewritten
        self.assertEqual([tuple(r) for r in self.q("SELECT id, state, state_reason, attach_token_hash FROM agents ORDER BY id")], before)
        self.assertEqual((self.hub.caller(token)["id"], self.hub.caller(late_token)["id"]), (desk, late))


class Redaction(ServerCase):
    """Q07, Q14: a known shape is removed whatever stands next to it; a key that names a secret hides its value."""

    def test_two_secrets_side_by_side_are_both_removed_in_either_order(self):
        """Q07: every pair of known shapes, every separator, every prefix. Nothing of either survives, not even its end."""
        left = []
        for prefix in PREFIXES:
            for first, (x, x_parts) in SHAPES.items():
                for second, (y, y_parts) in SHAPES.items():
                    for separator in SEPARATORS:
                        if (prefix.endswith("m") and first not in ANYWHERE) or (separator.endswith("m") and second not in ANYWHERE):
                            continue  # `sk-` or `xapp-` right after a letter: the stated limit, tested below
                        out = scrub(prefix + x + separator + y + " end")
                        if any(part in out for part in x_parts + y_parts):
                            left.append((prefix, first, separator, second, out))
        self.assertEqual(left, [])

    def test_a_distinctive_prefix_is_taken_wherever_it_stands(self):
        """Q07 class: glued to an option (`-p<key>`), to a word, to a digit, to another secret. Only `sk-` and `xapp-` ask for a boundary."""
        left = []
        for before in ("x", "9", "-p", "word", "\x1b[33"):
            for first in ANYWHERE:
                for glue in ("x", "9", "m"):
                    for second in ANYWHERE:
                        x, y = SHAPES[first], SHAPES[second]
                        out = scrub(before + ("m" if before.endswith("33") else "") + x[0] + glue + y[0] + " end")
                        if any(part in out for part in x[1] + y[1]):
                            left.append((before, first, glue, second, out))
        self.assertEqual(left, [])
        for letter in "abeprs":  # every Slack token letter that §7 names
            self.assertEqual(scrub(f"wordxox{letter}-SLACKTOKEN-slacktoken end"), f"word{REDACTED} end")
        for key in (SHAPES["anthropic"][0], SHAPES["openai"][0], "sk-" + "A" * 48, SHAPES["slack app"][0]):
            self.assertEqual(scrub(f"use {key} now"), f"use {REDACTED} now")
            self.assertEqual(scrub(f"ta{key}"), f"ta{key}")  # the stated limit: `task-ant-...`, `sandboxapp-...` must stay readable

    def test_a_hub_token_is_removed_wherever_it_stands(self):
        """Q07: the hub's own credential needs no boundary and is looked for before any other pattern sees the text."""
        for before in ("", "x", "9", "_", "-", ".", "eyJ", "sk-", "Bearer ", "AKIA", "aroom_", "abc" * 30):
            for after in ("", "x", "9", "_", "-", ".eyJ", "Bearer", " ", "A" * 60):
                self.assertNotIn(HUB_TOKEN, scrub(before + HUB_TOKEN + after), (before, after))
        self.assertEqual(scrub(f"x_{HUB_TOKEN}_{SHAPES['jwt'][0]}"), f"x_{REDACTED}")  # the auditor's case: one redaction for both
        self.assertEqual(scrub(HUB_TOKEN + "_Bearer AbCdEfGh12345678"), REDACTED + REDACTED)
        for tail, lure in (("-", "----BEGIN PRIVATE KEY-----\nMIIBODY\n-----END PRIVATE KEY-----"), ("--", "---BEGIN PRIVATE KEY-----\nMIIBODY"),
                           ("-----", "BEGIN PRIVATE KEY-----\nMIIBODY"), ("Bearer", " AbCdEfGh12345678"), ("_bearer", "\tAbCdEfGh12345678")):
            token = "aroom_" + "T" * (43 - len(tail)) + tail  # a token whose own last characters begin another shape
            out = scrub(f"creds: {token}{lure} end")
            self.assertEqual((("T" * 10) in out, "MIIBODY" in out, "AbCdEfGh" in out), (False, False, False), (tail, out))
        real = "aroom_" + "S" * 43  # review of this round: `aroom_` and a few characters in front must not use the match up
        for lead in range(0, 60):
            for text in (f"aroom_{'k' * lead}{real}", f"aroom_{'k' * lead}_{real}", f"aroom_{'k' * lead}{real} and more"):
                self.assertNotIn("S" * 10, scrub(text), text)

    def test_what_is_ordinary_text_stays(self):
        """The other direction: redaction that reaches further must not start eating prose, paths and names."""
        for text in ("see https://example.com/a_b-c.d?x=1 for the risk-assessment-document-v2",
                     "the task-list, ask-me-anything and desk-check pages", "obeyJack signed off; eyJ is a prefix",
                     "mcp__room__send_message", "/home/user/project/src/auth/token_store.py", "AKIA is how AWS key ids begin",
                     "a_room_ with a view", "Bearer of bad news", "sandboxapp-production, fluxapp-backend-team", "passphrase, pwd and authorization are key names"):
            self.assertEqual(scrub(text), text)
        self.assertEqual(scrub("key sk-ant-api03-ANTHRKEY_anthrkey-0123456789, then more"), f"key {REDACTED}, then more")
        self.assertEqual(scrub(f"{SHAPES['github'][0]}@github.com/owner/repo"), f"{REDACTED}@github.com/owner/repo")
        # Review of this round: what the human must read to decide stays readable. A redaction ends at `/`, `=` and a space.
        key = SHAPES["aws"][0]
        for text, shown in ((f"cp ./notes.txt /tmp/{key}/../.ssh/authorized_keys", f"cp ./notes.txt /tmp/{REDACTED}/../.ssh/authorized_keys"),
                            (f"curl https://h/keys/{key}/rotate/now.json?force=1", f"curl https://h/keys/{REDACTED}/rotate/now.json?force=1"),
                            (f"Credential={key}/20130524/us-east-1/s3/aws4_request", f"Credential={REDACTED}/20130524/us-east-1/s3/aws4_request"),
                            (f"export K={key}; rm -rf ~", f"export K={REDACTED}; rm -rf ~"), (f"The key is {key}.", f"The key is {REDACTED}.")):
            self.assertEqual(scrub(text), shown)

    def test_a_key_that_names_a_secret_hides_text_and_numbers(self):
        """Q14: passphrases, authorization in any compound, the short forms that stand alone; only a usage count stays."""
        secret = ("passphrase", "pass_phrase", "keyPassphrase", "PASSPHRASE", "passcode", "authorizationheader",
                  "AuthorizationHeader", "x-authorization", "proxyAuthorization", "authorisation_code", "pwd", "PWD",
                  "db_pwd", "dbPwd", "pass", "user_pass", "smtpPass", "auth", "password", "client_secret",
                  "bearer", "bearerValue", "jwt", "id_jwt", "privkey", "signing_key", "sshKey", "encryption_key", "master_key",
                  "creds", "awsCreds", "cred", "basicauth", "httpauth", "oauth", "oauth2", "pw", "db_pw", "psk", "otp", "otpCode",
                  "authentication", "client_key", "clientKey")
        plain = ("bypass", "passed", "passing", "compass", "passenger", "pwdump", "author", "authority", "path", "phrase",
                 "pin", "pin_version", "key", "keys", "primary_key", "signature", "dsn", "credit", "credits", "credible",
                 "powder", "pwned", "otpauthless", "description", "command", "file_path", "url", "query")
        self.assertEqual([k for k in secret if sanitize({k: "MARK-value"}) != {k: REDACTED}], [])
        self.assertEqual([k for k in plain if sanitize({k: "MARK-value"}) != {k: "MARK-value"}], [])
        self.assertEqual(
            sanitize({"password": 12345678, "pin_token": 4711, "token": 999999, "secret": 0.5, "api_key": [1, 2],
                      "auth": {"otp": 123456, "input_tokens": 3}, "enabled_secret": True, "passphrase": None}),
            {"password": REDACTED, "pin_token": REDACTED, "token": REDACTED, "secret": REDACTED,
             "api_key": [REDACTED, REDACTED], "auth": {REDACTED: REDACTED, "input_tokens": REDACTED},  # see the next test
             "enabled_secret": True, "passphrase": None})
        counts = {"usage": {"input_tokens": 12, "cacheReadInputTokens": 3, "total": 5}, "max_tokens": 4096, "token_count": 7.5}
        self.assertEqual(sanitize(counts), counts)
        for label in ("api_token", "apiToken", "server_token", "web_token", "read_token", "tool_use_secret", "tokens"):
            self.assertEqual(sanitize({label: 918273645}), {label: REDACTED}, label)  # counter words, but no count
        self.assertEqual(sanitize({"tokens": {"api": 8675309, "cache": "x"}}), {"tokens": {"api": REDACTED, "cache": REDACTED}})
        self.assertEqual(sanitize({"input_tokens": "MARK-text"}), {"input_tokens": REDACTED})  # a count, never a text

    def test_a_secret_used_as_a_mapping_key_is_hidden_under_a_key_that_names_one(self):
        """Limit 19 of round 2, closed: `tokens: {<token>: ...}` keeps nothing of the token; usage labels are kept."""
        self.assertEqual(sanitize({"tokens": {"OPAQUE-MARK": {"expires": "soon"}}, "password": {"hunter-MARK": True},
                                   "api_keys": [{"k-MARK": "label"}], "plain": {"OPAQUE": "kept", HUB_TOKEN: 1}}),
                         {"tokens": {REDACTED: {REDACTED: REDACTED}}, "password": {REDACTED: True},
                          "api_keys": [{REDACTED: REDACTED}], "plain": {"OPAQUE": "kept", REDACTED: 1}})
        counts = {"token_usage": {"input": 5, "output": 7, "total": {"reasoningOutputTokens": 4}}}
        self.assertEqual(sanitize(counts), counts)
        self.assertEqual(sanitize({"api_tokens": {"OPAQUE-MARK": 1}}), {"api_tokens": {REDACTED: 1}})  # a count of tokens, not their names

    async def test_adjacent_secrets_do_not_reach_the_database_or_a_recipient(self):
        """Q07: through the real room tool, in both orders and with both separators the audit used."""
        await self.agent("author")
        desk, _ = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        jwt, google = SHAPES["jwt"][0], SHAPES["google"][0]
        bodies = [f"x{s}{a}{s}{b}" for s in ("_", "-") for a, b in ((HUB_TOKEN, jwt), (jwt, HUB_TOKEN), (google, jwt), (jwt, google))]
        for body in bodies:
            await self.fakes["author"].call("send_message", to=["desk"], text=body)
        received = [m["text"] for m in self.hub.read_messages(desk)["messages"]]
        stored = self.dump()
        self.assertEqual(len(received), len(bodies))
        for text in (stored, *received):
            for part in ("Q" * 20, "G" * 20, *SHAPES["jwt"][1]):
                self.assertNotIn(part, text)

    async def test_named_secrets_do_not_reach_permission_history_on_either_decision(self):
        """Q14: the request's input, its subject and the rule remembered from it, whether allowed or denied."""
        a = await self.agent("a")
        data = {"passphrase": "MARK-phrase", "authorizationheader": "MARK-header", "pwd": "MARK-pwd", "pass": "MARK-pass",
                "pin_token": 471100, "nested": {"proxyAuthorization": ["MARK-list"]}}
        for allow in (True, False):
            waiting, rid = await self.ask(a, "mcp__fixture__inspect", **data, decision=str(allow))
            self.hub.decide(rid, allow, remember="agent")
            self.assertEqual((await waiting)[0], allow)
        stored = self.dump()
        for value in ("MARK-phrase", "MARK-header", "MARK-pwd", "MARK-pass", "471100", "MARK-list"):
            self.assertNotIn(value, stored)
        self.assertEqual([r[0] for r in self.q("SELECT decision FROM permission_rules")], ["deny"])  # a redacted subject is no allow rule


class Cancellation(HubCase):
    """Q05: a start that is cancelled, wherever it is cancelled, does not leave a launch that nothing will stop."""
    adapter = Held

    async def test_a_start_cancelled_at_any_of_its_awaits_ends_its_launch(self):
        self.hub.add_profile("claude", "other")
        seen = set()
        for yields in range(12):
            a = await self.agent(f"a{yields}", start=False)
            starting = asyncio.create_task(self.hub.start_agent(a))
            for _ in range(yields):
                await asyncio.sleep(0)
            verified = a in self.hub.adapters
            if starting.done():
                seen.add("returned")
                await starting
                self.assertEqual((self.state(a), a in self.hub.adapters), ("idle", True))  # it returned: the launch is live
                await self.hub.stop_agent(a)
                continue
            fake = self.fakes.get(f"a{yields}")
            starting.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await starting
            if fake is None:  # cancelled before it ran at all: there never was a launch
                seen.add("never began")
                self.assertEqual((a in self.hub.launches, self.state(a), self.hub.agent(a)["exit_confirmed"]), (False, "stopped", 1))
                continue
            seen.add("cancelled after verification" if verified else "cancelled before verification")
            self.assertEqual((a in self.hub.tokens.values(), a in self.hub.adapters, a in self.hub.launches, fake.stopped),
                             (False, False, False, True), yields)
            self.assertEqual((self.state(a), self.hub.agent(a)["exit_confirmed"], self.hub.agent(a)["state_reason"]),
                             ("stopped", 1, "start cancelled"))
        self.assertEqual(seen, {"never began", "cancelled before verification", "cancelled after verification", "returned"})
        self.hub.lock_provider("claude", "other")  # every exit was confirmed, so no account is still reserved

    async def test_a_start_whose_launch_was_fenced_before_it_returned_says_so(self):
        """Review of this round: a start either returns with a live launch or leaves none, and does not report the latter as the former."""
        async def violates(adapter, text):
            await adapter.emit({"type": "violation", "detail": "ran a command without asking"})

        class AtOnce(FakeAdapter):  # its first turn runs, and breaks the rules, before the send returns
            async def send(self, text, steer=False):
                await violates(self, text)

        self.adapter = AtOnce
        a = await self.agent("a", start=False)
        await self.send(None, ["a"], "go")
        with self.assertRaisesRegex(HubError, "a was halted while starting"):
            await self.hub.start_agent(a)
        await until(lambda: a not in self.hub.launches)
        self.assertEqual((self.state(a), self.fakes["a"].stopped, self.hub.agent(a)["exit_confirmed"]), ("refused", True, 1))

    async def test_a_cancelled_start_whose_stop_fails_keeps_its_account(self):
        """Q05 class: the cleanup of a cancelled start is a stop like any other; unconfirmed, it reserves the account."""
        self.hub.add_profile("claude", "other")
        a = await self.agent("a", start=False)
        starting = asyncio.create_task(self.hub.start_agent(a))
        while a not in self.hub.adapters:  # to its last await: verified, and not yet returned
            await asyncio.sleep(0)
        fake = self.fakes["a"]
        fake.fail.add("stop")
        self.assertFalse(starting.done())
        starting.cancel()
        with self.assertRaises(asyncio.CancelledError), self.assertLogs("agent_room", "ERROR"):
            await starting
        self.assertEqual((self.hub.agent_for_token(fake.token), a in self.hub.launches, self.state(a)), (None, True, "stopping"))
        with self.assertRaisesRegex(HubError, "have not been confirmed stopped"):
            self.hub.lock_provider("claude", "other")
        fake.fail.clear()
        await self.hub.stop_agent(a)
        self.hub.lock_provider("claude", "other")


class Stops(HubCase):
    """What the interrupted lifecycle review found: three ways a stop, or the lack of one, was reported wrongly."""
    adapter = Held

    async def test_a_stop_that_stops_nothing_says_so(self):
        a = await self.agent("a")
        await self.hub.stop_agent(a)
        self.assertIsNone(await self.hub.stop_agent(a))  # stopped and confirmed: stopping it again is no error
        with self.assertRaisesRegex(HubError, "no agent 987654"):
            await self.hub.stop_agent(987654)
        self.hub.db.execute("UPDATE agents SET exit_confirmed=0 WHERE id=?", (a,))  # as a hub that crashed left it
        with self.assertRaisesRegex(HubError, "left unconfirmed by an earlier hub"):
            await self.hub.stop_agent(a)
        self.hub.confirm_stopped(a)
        self.assertIsNone(await self.hub.stop_agent(a))
        desk, token = self.hub.create_agent(self.room, "desk", "codex", "main", kind="attached")
        with self.assertRaisesRegex(HubError, "cut off by revoking its token"):
            await self.hub.stop_agent(desk)
        self.assertEqual(self.hub.caller(token)["id"], desk)

    async def test_the_note_of_a_failed_stop_survives_a_long_reason(self):
        a = await self.agent("a")
        fake = self.fakes["a"]
        fake.fail.add("stop")
        with self.assertLogs("agent_room", "ERROR"):
            await fake.emit({"type": "violation", "detail": "d" * 600})
            await until(lambda: self.hub.launches[a].ending is None)
        state, reason = self.state(a), self.hub.agent(a)["state_reason"]
        self.assertEqual((state, len(reason), reason[:65]),
                         ("refused", 500, "stop failed (RuntimeError), the process may still be running; uns"))
        fake.fail.clear()
        await self.hub.stop_agent(a)

    async def test_a_start_up_that_quarantines_leaves_no_close_behind(self):
        """A close scheduled by a hub that never came to be would close its lock's number under the next hub."""
        await self.hub.close()
        connect = sqlite3.connect

        def stuck(database, *args, **kwargs):  # the restart rule's transaction can be neither committed nor rolled back
            db = connect(database, *args, **kwargs)
            if kwargs.get("isolation_level", "") is None:
                db.set_authorizer(lambda op, arg, *rest: sqlite3.SQLITE_DENY
                                  if op == sqlite3.SQLITE_TRANSACTION and arg in ("COMMIT", "ROLLBACK") else sqlite3.SQLITE_OK)
            return db

        before = asyncio.all_tasks()
        with patch.object(sqlite3, "connect", stuck), self.assertLogs("agent_room", "CRITICAL"), \
                self.assertRaises(sqlite3.DatabaseError):
            Hub(self.dir, self.factory)
        left = asyncio.all_tasks() - before
        self.hub = Hub(self.dir, self.factory)  # takes the descriptor numbers the failed one released
        for _ in range(5):
            await asyncio.sleep(0)  # whatever the failed hub left scheduled would run now
        self.assertEqual([task.cancelled() for task in left], [True])  # the close it had scheduled never ran
        with self.assertRaisesRegex(HubError, "already owns"):
            Hub(self.dir, self.factory)


class Delivery(HubCase):
    """Q13: a credit is spent only by a turn that is on record as delivered."""
    adapter = Held

    def budget(self):
        return tuple(self.q("SELECT paused, auto_turns_left FROM rooms")[0])

    async def test_a_turn_that_could_not_be_recorded_returns_its_credit_and_ends_its_launch(self):
        """Q13: accepted on the last credit, the mark fails. The credit comes back; only a human start offers it again."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        sender, target = await self.agent("sender"), await self.agent("target")
        self.hub.db.execute(f"CREATE TEMP TRIGGER no_mark BEFORE UPDATE ON deliveries {ABORT}")
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(sender, ["target"], "one peer turn")
            await until(lambda: target not in self.hub.launches)
        first = self.fakes["target"]
        self.assertEqual((len(first.turns), self.budget(), self.q("SELECT state FROM deliveries")[0][0]), (1, (0, 1), "queued"))
        await asyncio.sleep(0.05)
        self.assertEqual((len(first.turns), target in self.hub.launches), (1, False))  # nothing retries without the human
        with self.assertLogs("agent_room", "ERROR"), self.assertRaisesRegex(HubError, "target was halted while starting"):
            await self.hub.start_agent(target)  # the mark still fails: the same again, one human start per turn, and
        await until(lambda: target not in self.hub.launches)  # the start says that its launch did not survive it
        self.assertEqual((len(self.fakes["target"].turns), self.budget()), (1, (0, 1)))
        self.hub.db.execute("DROP TRIGGER no_mark")
        await self.hub.start_agent(target)
        await until(lambda: not self.hub._delivering)
        self.assertEqual((len(self.fakes["target"].turns), self.q("SELECT state FROM deliveries")[0][0], self.budget()),
                         (1, "delivered", (0, 0)))

    async def test_a_turn_is_on_record_as_delivered_whole_or_not_at_all(self):
        """Review of this round: the mark of a turn's messages is one transaction. Half a turn on record would
        never be offered again, although the launch that took it was stopped at once."""
        target = await self.agent("target", start=False)
        for text in ("first", "second"):
            await self.send(None, ["target"], text)
        second = self.q("SELECT MAX(id) FROM messages")[0][0]
        self.hub.db.execute(f"CREATE TEMP TRIGGER no_mark BEFORE UPDATE ON deliveries WHEN old.message_id={second} {ABORT}")
        with self.assertLogs("agent_room", "ERROR"), self.assertRaisesRegex(HubError, "halted while starting"):
            await self.hub.start_agent(target)
        self.hub.db.execute("DROP TRIGGER no_mark")
        self.assertEqual([r[0] for r in self.q("SELECT state FROM deliveries ORDER BY message_id")], ["queued", "queued"])
        await until(lambda: target not in self.hub.launches)
        await self.hub.start_agent(target)
        await until(lambda: not self.hub._delivering)
        turn, = self.fakes["target"].turns
        self.assertTrue("first" in turn and "second" in turn)
        self.assertEqual([r[0] for r in self.q("SELECT state FROM deliveries ORDER BY message_id")], ["delivered", "delivered"])

    async def test_a_credit_that_is_not_on_record_as_spent_pays_for_no_turn(self):
        """Review of this round's fixes: the debit is read back. A budget of one buys one peer turn, not as many as are sent."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        sender, target = await self.agent("sender"), await self.agent("target")
        self.hub.db.set_authorizer(lambda op, arg, *rest: sqlite3.SQLITE_IGNORE
                                   if (op, arg, *rest[:1]) == (sqlite3.SQLITE_UPDATE, "rooms", "auto_turns_left") else sqlite3.SQLITE_OK)
        try:
            with self.assertLogs("agent_room", "ERROR"):
                await self.send(sender, ["target"], "a peer turn")
                await until(lambda: target not in self.hub.launches)  # it could not be paid for: the launch is ended
        finally:
            unhook(self.hub.db)
        self.assertEqual((self.fakes["target"].turns, self.budget(), self.q("SELECT state FROM deliveries")[0][0]), ([], (0, 1), "queued"))

    async def test_when_the_credit_cannot_be_returned_either_the_room_waits_for_the_human(self):
        """Q13, the stated limit: storage refuses the refund too. The credit is lost, never minted; the room pauses."""
        self.hub.db.execute("UPDATE rooms SET auto_turn_budget=1, auto_turns_left=1")
        sender, target = await self.agent("sender"), await self.agent("target")
        self.hub.db.execute(f"CREATE TEMP TRIGGER no_mark BEFORE UPDATE ON deliveries {ABORT}")
        self.hub.db.execute(f"CREATE TEMP TRIGGER no_refund BEFORE UPDATE OF auto_turns_left ON rooms "
                            f"WHEN new.auto_turns_left > old.auto_turns_left {ABORT}")
        with self.assertLogs("agent_room", "ERROR"):
            await self.send(sender, ["target"], "one peer turn")
            await until(lambda: target not in self.hub.launches)
        self.hub.db.execute("DROP TRIGGER no_mark")
        self.hub.db.execute("DROP TRIGGER no_refund")
        self.assertEqual(self.budget(), (0, 0))
        await self.hub.start_agent(target)
        await until(lambda: not self.hub._delivering)
        self.assertEqual((self.fakes["target"].turns, self.budget(), self.q("SELECT state FROM deliveries")[0][0]),
                         ([], (1, 0), "queued"))
        await self.hub.resume_room(self.room)
        await until(lambda: self.fakes["target"].turns)
