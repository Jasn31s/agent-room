"""The files of a project, for the human's editor (ARCHITECTURE §9). It knows nothing of the hub.

Agents can write in the same folders, and can put a link in the place of anything at any moment (§10.1). So everything is
reached through folders that are opened name by name, and no link is followed: what is shown and saved is in the project.
"""
import errno
import hashlib
import os
import re
import secrets
import stat
import threading
from contextlib import suppress

from .verify import GitError, _create, _open

SIZE = 1 << 21   # bytes of a file that can be opened, or saved
ENTRIES = 5000   # names in a list. shortcut: a folder with more shows the first ones; pages when somebody needs the rest
_SAVING = threading.Lock()  # two of the human's own tabs must not both find the file as they had read it


def _names(path, least=1):
    names = path.split("/") if path and isinstance(path, str) else []
    if not isinstance(path, str) or len(names) < least or {"", ".", ".."} & set(names) or "\0" in path:
        raise GitError("that is no path in this project")
    return names


def _kind(entry):
    return "link" if entry.is_symlink() else "folder" if entry.is_dir() else "file" if entry.is_file(follow_symlinks=False) else "other"


def look(root, path):
    """What is in a folder: folders first. A link is listed and leads nowhere. `.git` is left out: nothing in it is for an editor."""
    folder = _open(*root, *_names(path, 0))
    try:
        with os.scandir(folder) as entries:
            found = [{"name": e.name, "kind": _kind(e)} for e in entries if e.name != ".git"]
    finally:
        os.close(folder)
    found.sort(key=lambda e: (e["kind"] != "folder", e["name"].lower(), e["name"]))
    return {"entries": found[:ENTRIES], "more": len(found[ENTRIES:])}


def _bytes(folder, name, how=os.O_RDONLY):
    """A file and its mode. It does not wait: a named pipe can stand there."""
    try:
        fd = os.open(name, how | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOCTTY, dir_fd=folder)
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise GitError(f"{name} is a link, and links are not followed here: open the file that it leads to") from None
        raise GitError(f"{name}: {e.strerror}") from None
    try:
        mode = os.fstat(fd).st_mode
        if not stat.S_ISREG(mode):
            raise GitError(f"{name} is not a file")
        with open(fd, "rb", closefd=False) as file:
            data = file.read(SIZE + 1)
    finally:
        os.close(fd)
    _fits(name, data)
    return data, stat.S_IMODE(mode)


def _fits(name, data):
    if len(data) > SIZE:
        raise GitError(f"{name} is larger than {SIZE >> 20} MB: use the terminal")


def _text(name, data):
    """The text of a file, and how its lines end. Only what can be saved again to the byte is opened."""
    try:
        text = data.decode()
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise GitError(f"{name} is not text in UTF-8")
    ends = set(re.findall("\r\n|\r|\n", text))
    if len(ends) > 1 or "\r" in ends:  # an editor knows one way only, and would change every line
        raise GitError(f"the lines of {name} end in different ways, and saving would change them all: use the terminal")
    return text.replace("\r\n", "\n"), "\r\n" in ends


def _version(data):
    return hashlib.sha256(data).hexdigest()


def read(root, path):
    """A text file, and the version that save() has to be given to replace it. In the text every line ends in \\n."""
    *above, name = _names(path)
    folder = _open(*root, *above)
    try:
        data, _ = _bytes(folder, name)
    finally:
        os.close(folder)
    return {"text": _text(name, data)[0], "version": _version(data)}


def save(root, path, text, version):
    """Write a file that is still as it was read, or a new one where there is none (version None). Returns its new version.

    It is replaced whole, by a rename, with the mode and the line ends that it had. shortcut: the new file has none of the old one's
    extended attributes, and is no longer the same file under its other hard links; copy the attributes when somebody misses them.
    """
    *above, name = _names(path)
    try:
        data = _text(name, text.encode())[0].encode()  # as it could be opened again
    except (AttributeError, UnicodeEncodeError):
        raise GitError("that is no text") from None
    if version is None:
        os.close(_open(*root))  # it is there: only what is below it may be made
    folder = _open(*root, *above, make=version is None)
    try:
        with _SAVING:
            if version is None:
                _fits(name, data)
                try:
                    _create(folder, name, data)
                except FileExistsError:
                    raise GitError(f"{name} already exists, so nothing was saved") from None
            else:
                kept, mode = _bytes(folder, name, os.O_RDWR)  # for writing too: a rename would not ask whether the human may
                if _text(name, kept)[1]:
                    data = data.replace(b"\n", b"\r\n")
                _fits(name, data)  # or it could not be opened again
                _replace(folder, name, data, mode, version)
    finally:
        os.close(folder)
    return {"version": _version(data)}


def _replace(folder, name, data, mode, version):
    new = f".{secrets.token_hex(8)}.agent-room"
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fchmod(fd, mode)
            os.fsync(fd)
        # As late as possible. shortcut: what an agent writes between this look and the rename, some microseconds, is lost;
        # an exchange of the two files (renameat2, renamex_np) when that is not good enough.
        if _version(_bytes(folder, name)[0]) != version:
            raise GitError(f"{name} has changed since you opened it, so nothing was saved: open it again to see what is there now")
        os.rename(new, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        with suppress(FileNotFoundError):
            os.unlink(new, dir_fd=folder)
        raise
