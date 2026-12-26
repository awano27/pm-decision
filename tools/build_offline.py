"""Build the single-file Kimeru notebook. No downloads, user configuration or timestamps."""
import argparse
import base64
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
TARGET = ROOT / "Kimeru.html"


def _source(name):
    return (WEB / name).read_text(encoding="utf-8").strip()


def _digest(text):
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def render():
    # Use the same vocabulary as the Python checks. No import or settings lookup in the HTML.
    from kimeru import premise_check, reply_check

    parts = [
        reply_check.browser_source(_source("reply.js")),
        premise_check.browser_source(_source("premise.js")),
        *(_source(name) for name in ("notebook.js", "ui.js", "records.js", "review.js", "files.js",
                                    "revisions.js", "commitments.js", "app.js")),
    ]
    script = "\n(() => {\n'use strict';\n" + "\n\n".join(parts) + "\n})();\n"
    css = "\n" + _source("style.css") + "\n"
    if "</script" in script.lower() or "</style" in css.lower():
        raise ValueError("Unexpected closing tag in offline source")
    return (_source("page.html")
            .replace("@@SCRIPT_HASH@@", _digest(script)).replace("@@STYLE_HASH@@", _digest(css))
            .replace("@@STYLE@@", css).replace("@@SCRIPT@@", script)) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if Kimeru.html needs rebuilding")
    args = parser.parse_args()
    html = render()
    if args.check:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != html:
            raise SystemExit("Run python tools/build_offline.py to update Kimeru.html")
    else:
        TARGET.write_text(html, encoding="utf-8", newline="\n")
    print(f"{TARGET.name} ({len(html.encode('utf-8')):,} bytes)")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main()
