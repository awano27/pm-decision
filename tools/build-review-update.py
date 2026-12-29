"""Build the side-by-side Windows review update from the integrated checkout, without user state."""
import argparse
import hashlib
import io
import json
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ("tools/teams-self.ps1", "tools/teams-copilot.ps1", "tools/toast.ps1", "tools/outlook-mail.ps1", "LICENSE")
OUTER = ("verify-update.cmd", "run-review-day.cmd", "tools/start-kimeru-day.ps1", "tools/verify-update.ps1",
         "docs/usage.md", "docs/reference.md", "LICENSE", "SECURITY.md")


def read(name):
    path = ROOT / name
    if path.is_symlink() or not path.resolve(strict=True).is_relative_to(ROOT):
        raise ValueError(f"Unexpected external path {name}")
    data = path.read_bytes()
    if name.endswith(".cmd"):
        data = data.decode("ascii").replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")
    return data


def archive(root, members):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        for name, data in sorted(members.items()):
            info = ZipInfo(f"{root}/{name}")
            info.create_system = 0
            info.external_attr = 0x20
            z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def build(label):
    # Never collect the working tree recursively. Runtime directories match pyproject.toml.
    tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "kimeru", "graphs", "playbooks", "examples"],
                                      cwd=ROOT).decode("utf-8").split("\0")
    allowed = {"kimeru": ".py", "graphs": ".json", "playbooks": ".json", "examples": ".json"}
    files = [n for n in tracked if n.count("/") == 1 and n.endswith(allowed[n.split("/")[0]])]
    runtime = {n: read(n) for n in [*files, *RUNTIME]}
    if not {"kimeru/cli.py", "kimeru/ai_suitability.py", "kimeru/notify.py",
            "graphs/teams_chat.json", "examples/try_release_delay.json"} <= runtime.keys():
        raise ValueError("Missing runtime files")
    inner = archive("kimeru-source", runtime)
    manifest = dict(schema_version=1, archive="kimeru-update.zip", root="kimeru-source",
                    label=label, sha256=hashlib.sha256(inner).hexdigest())
    outer = {n: read(n) for n in OUTER}
    outer["START-HERE.txt"] = read("docs/update-quickstart.txt").decode("utf-8-sig").replace(
        "\r\n", "\n").replace("\n", "\r\n").encode("utf-8-sig")
    outer["kimeru-update.zip"] = inner
    outer["kimeru-update.json"] = (json.dumps(manifest, indent=2) + "\n").encode("ascii")
    return archive(label, outer)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    target = args.destination
    if target.suffix != ".zip" or not target.stem.isascii() or not target.stem.replace("-", "").isalnum():
        parser.error("Choose an ASCII .zip name with letters, numbers and hyphens")
    data = build(target.stem)
    digest = hashlib.sha256(data).hexdigest()
    with target.open("xb") as stream:
        stream.write(data)
    print(f"{digest}  {target.name}")
