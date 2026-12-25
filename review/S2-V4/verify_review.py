"""Verify an S2-V4 review overlay without importing or running any candidate module.

Run under Python 3.11+ in a normal Git clone. With --export, create a new
source directory outside the checkout. Inputs and Run artifacts are separate.
"""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_path(key):
    p = PurePosixPath(key)
    check(not p.is_absolute() and key == p.as_posix() and key and
          not set(p.parts).intersection({"..", ".", ".git"}) and
          ":" not in key and "\\" not in key, "unsafe source path: " + key)
    return Path(*p.parts)


def exactly(stream, size):
    data = stream.read(size)
    check(len(data) == size, "truncated Git blob")
    return data


def verify(export=None):
    plan = json.loads((HERE / "sources.json").read_bytes())
    meta = json.loads((HERE / "review.json").read_bytes())
    files = plan["files"]
    fingerprint = digest(json.dumps(files, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode("utf-8"))
    check(plan["format"] == "review-overlay-v1" and
          fingerprint == plan["inventory_sha256"] == meta["inventory_sha256"],
          "source inventory differs")

    base = plan["baseline"]
    check(git("rev-parse", base + "^{tree}").decode().strip() == plan["base_tree"],
          "baseline tree differs")
    entries = {}
    for item in git("ls-tree", "-rz", "--full-tree", base).split(b"\0"):
        if not item:
            continue
        descriptor, raw_name = item.split(b"\t", 1)
        mode, kind, oid = descriptor.decode().split()
        check(kind == "blob" and mode in {"100644", "100755"}, "unexpected Git entry")
        entries[raw_name.decode("utf8")] = (mode, oid)
    overlay = plan["overlay"]
    crlf = set(plan["crlf_from_lf"])
    check(set(files) == set(entries) | set(overlay), "source coverage differs")
    check(crlf <= set(entries) - set(overlay), "invalid line ending list")
    check(all(files[k] == v for k, v in overlay.items()), "overlay identity differs")
    check(set(overlay) == {p.relative_to(HERE / "source").as_posix()
                           for p in (HERE / "source").rglob("*") if p.is_file()},
          "unexpected review files")
    if export:
        export = export.resolve()
        check(not export.is_relative_to(ROOT), "use a new directory outside the checkout")
        export.mkdir(exist_ok=False)
    with subprocess.Popen(["git", "-C", str(ROOT), "cat-file", "--batch"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as gitproc:
        try:
            for key, expected in sorted(files.items()):
                relative = safe_path(key)
                if key in overlay:
                    candidate = HERE / "source" / relative
                    check(not candidate.is_symlink() and candidate.resolve().is_relative_to(HERE / "source"),
                          "overlay escapes directory")
                    data = candidate.read_bytes()
                else:
                    oid = entries[key][1].encode("ascii")
                    gitproc.stdin.write(oid + b"\n")
                    gitproc.stdin.flush()
                    fields = gitproc.stdout.readline().split()
                    check(len(fields) == 3 and fields[:2] == [oid, b"blob"], "missing blob: " + key)
                    data = exactly(gitproc.stdout, int(fields[2]))
                    check(exactly(gitproc.stdout, 1) == b"\n", "broken batch response")
                    if key in crlf:
                        data = data.replace(b"\n", b"\r\n")
                check(digest(data) == expected, "content differs: " + key)
                if key == meta["schema"]:
                    check(expected == meta["rule_authority_sha256"], "unbound rule")
                if export:
                    target = export / relative
                    target.parent.mkdir(exist_ok=True, parents=True)
                    with target.open("xb") as stream:
                        stream.write(data)
                    if entries.get(key, ("100644",))[0] == "100755":
                        target.chmod(0o755)
        finally:
            gitproc.stdin.close()
        check(gitproc.wait() == 0, "git cat-file failed")
    print("Verified", len(files), "files against", base, "plus", len(overlay), "review files")
    print("Inventory SHA-256:", fingerprint)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="New directory outside the repository")
    verify(parser.parse_args().export)
