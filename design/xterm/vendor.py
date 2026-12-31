"""xterm.js as the page's content policy allows it: npm pack @xterm/xterm@6.0.0, then python -I design/xterm/vendor.py xterm-xterm-6.0.0.tgz

The policy refuses <style> elements and style="" attributes. xterm.js makes both, in four places. It gets the two ways that a
script the policy trusts has anyway: a constructed style sheet (<own-style>, developer.js), and element.style. Nothing else differs from npm's file.
"""
import base64
import hashlib
import sys
import tarfile
from pathlib import Path

INTEGRITY = "sha512-TQwDdQGtwwDt+2cgKDLn0IRaSxYu1tSUjgKarSDkUM0ZNiSRXFpjxEsvc/Zgc5kq5omJ+V0a8/kIM2WD3sMOYg=="  # npm view @xterm/xterm@6.0.0 dist.integrity
CHANGES = [('createElement("style")', 'createElement("own-style")', 3),
           ('t.setAttribute("style",`${t.getAttribute("style")||""}${e};`)', 't.style.cssText+=`${e};`', 1),
           ("function kl(s,t){return t?", 'function kl(s,t){return s=s.replace(/[\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f-\\x9f]/g,""),t?', 1),  # else what is pasted can end the paste, or interrupt the shell, and press Enter
           ("\n//# sourceMappingURL=xterm.mjs.map", "", 1)]  # the hub does not serve it


def main(tgz):
    data = Path(tgz).read_bytes()
    assert INTEGRITY == "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode(), "not npm's file"
    with tarfile.open(tgz) as tar:
        script, css, terms = (tar.extractfile(f"package/{name}").read().decode() for name in ("lib/xterm.mjs", "css/xterm.css", "LICENSE"))
    for old, new, times in CHANGES:
        assert script.count(old) == times, f"{old} is there {script.count(old)} times"
        script = script.replace(old, new)
    folder = Path(__file__).parents[2] / "agent_room" / "static" / "vendor"
    for name, text in (("xterm.mjs", script), ("xterm.css", css), ("xterm.LICENSE", terms)):
        (folder / name).write_text(text)


if __name__ == "__main__":
    main(*sys.argv[1:])
