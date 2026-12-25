"""Check the independent candidate by Git objects and the current approved external input.

Run from this candidate branch in a full clone. --export requires a new directory.
An ordinary checkout can have a different byte identity because of EOL settings.
"""
import argparse
import hashlib
import json
from importlib.metadata import version
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def must(ok, reason):
    if not ok:
        raise ValueError(reason)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args])


def hashbytes(data):
    return hashlib.sha256(data).hexdigest()


def validate(export=None):
    cfg = json.loads((HERE / "candidate.json").read_bytes())
    records = cfg["files"]
    sig = hashbytes(json.dumps(records, separators=(",", ":"), sort_keys=True,
                               ensure_ascii=False).encode("utf8"))
    must(sig == cfg["scope_sha256"], "file list differs")
    base = cfg["review_commit"]
    must(git("rev-parse", "HEAD^").decode().strip() == base, "wrong candidate parent")
    reviewed = json.loads(git("show", base + ":review/S2-V4/sources.json"))
    must(reviewed["inventory_sha256"] == cfg["approved_scope_sha256"], "wrong review")
    changed = {p for p in set(records) | set(reviewed["files"])
               if records.get(p) != reviewed["files"].get(p)}
    must(changed == set(cfg["supplement"]), "unexpected changes to the reviewed sources")
    blobs = {}
    for x in git("ls-tree", "-rz", "HEAD").split(b"\0"):
        if not x:
            continue
        fields, name = x.split(b"\t", 1)
        mode, kind, oid = fields.split()
        must(kind == b"blob" and mode in (b"100644", b"100755"), "unexpected file kind")
        blobs[name.decode("utf8")] = (mode, oid)
    prefix = HERE.relative_to(ROOT).as_posix() + "/"
    must({p for p in blobs if not p.startswith("review/")} == set(records), "candidate tree drift")
    must(git("show", "HEAD:" + prefix + "candidate.json") == (HERE/"candidate.json").read_bytes()
         or json.loads(git("show", "HEAD:" + prefix + "candidate.json")) == cfg,
         "metadata differs from candidate commit")
    if export:
        export = export.resolve()
        must(not export.is_relative_to(ROOT.resolve()), "export outside candidate")
        export.mkdir(exist_ok=False)
    contract = None
    with subprocess.Popen(["git", "-C", str(ROOT), "cat-file", "--batch"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            for key, expected in sorted(records.items()):
                mode, oid = blobs[key]
                child.stdin.write(oid + b"\n")
                child.stdin.flush()
                header = child.stdout.readline().split()
                must(header[:2] == [oid, b"blob"], key)
                data = child.stdout.read(int(header[2]))
                must(child.stdout.read(1) == b"\n", key)
                if key in cfg["restore_crlf"]:
                    data = data.replace(b"\n", b"\r\n")
                must(hashbytes(data) == expected, "wrong source: " + key)
                if key == cfg["policy_contract"]:
                    contract = json.loads(data)
                if export:
                    dst = export/key
                    must(dst.resolve().is_relative_to(export), key)
                    dst.parent.mkdir(exist_ok=True, parents=True)
                    with dst.open("xb") as f:
                        f.write(data)
                    if mode == b"100755":
                        dst.chmod(0o755)
        finally:
            child.stdin.close()
        must(child.wait() == 0, "Git blob read failed")
    if export:
        (export / "tmp").mkdir(exist_ok=True)
    must(contract["dependencies"] == cfg["versions"], "inconsistent version lock")
    for name, required in contract["dependencies"].items():
        must(version(name) == required, "wrong installed dependency: " + name)
    for key, spec in contract["bindings"].items():
        p = Path(spec["absolute_path"])
        must(p.is_absolute() and p.resolve(strict=True).as_posix() == spec["absolute_path"], key)
        must(not p.resolve().is_relative_to(ROOT.resolve()), "external input required")
        if export:
            must(not p.resolve().is_relative_to(export), "external input required")
        raw = p.read_bytes()
        must(hashbytes(raw) == spec["sha256"], "unapproved rule raw bytes")
        must(all(x["freeze"]["rule"] == spec for x in cfg["identities"].values()), "rule differs")
        must(json.loads(raw)["format_version"] == spec["format_version"], "unsupported rule version")
    print("Candidate checks passed:", len(records), "files.", sig)
    print("No task invoked; no performance authorization.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    validate(parser.parse_args().export)
