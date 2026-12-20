"""Compare source consumers with a prebuilt, digest-bound selected-record index."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import statistics
import sys
from time import perf_counter
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fdna import formation_source as source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run, output = args.run.resolve(), args.output.resolve()
    if output.is_relative_to(run) or output.exists():
        parser.error("use a fresh output directory outside the retained Run")
    output.mkdir(parents=True)
    commit = source.parse((run / "commit.json").read_bytes())
    pointer = commit["stages"]["source_package"]
    revision = source.within(run, pointer["revision"])
    assert source.file_hash(revision / "publication_manifest.json") == pointer["publication_sha256"]
    payload = revision / "payload"
    release = source.parse((revision / "publication_manifest.json").read_bytes())["files"]

    def released_bytes(relative):
        data = source.within(payload, relative).read_bytes()
        assert hashlib.sha256(data).hexdigest() == release["payload/" + relative]["sha256"]
        return data

    records = {}
    started = perf_counter()
    for row in source.parse(released_bytes("index.json"))["targets"]:
        target, cid = row["target"], row["selected_joint_candidate_id"]
        relative = row["files"]["evidence"].replace("\\", "/")
        archive = source.within(payload, relative)
        archive_hash = source.file_hash(archive)
        assert archive_hash == release["payload/" + relative]["sha256"]
        storage = source.parse(released_bytes(target + "/storage_manifest.json"))
        name = "feasibility/team_report.json"
        with zipfile.ZipFile(archive) as bundle:
            assert len(bundle.namelist()) == len(set(bundle.namelist()))
            assert bundle.getinfo(name).file_size <= source.MAX_ENTRY
            raw = bundle.read(name)
        entry_hash = hashlib.sha256(raw).hexdigest()
        assert entry_hash == storage["original_entries"][name]["sha256"]
        report = source.parse(raw)
        selected = [a for a in report["analyses"] if cid in a["candidate_ids"]]
        assert len(selected) == 1
        record = {k: report[k] for k in ("input_snapshot", "input_hash", "context")}
        record.update(candidates={cid: report["candidates"][cid]}, analyses=selected)
        path = output / f"selected-{len(records)}.json"
        path.write_text(json.dumps(record, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        records[target] = (cid, entry_hash, archive_hash, path, source.file_hash(path))
        del raw, report, record
    preparation = perf_counter() - started

    def load_selected(target, cid, entry_hash, archive_hash):
        wanted_cid, wanted_entry, wanted_archive, path, digest = records[target]
        assert (cid, entry_hash, archive_hash) == (wanted_cid, wanted_entry, wanted_archive)
        raw = path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == digest
        return source.parse(raw)

    code = inspect.getsource(source.load_bundle)
    marker = "report = parse(raw)"
    assert code.count(marker) == 1
    namespace = dict(vars(source), load_selected=load_selected)
    exec(compile(code.replace(marker, "report = load_selected(target, cid, entry_hash, manifest[relative]['sha256'])"),
                 "<isolated consumer candidate>", "exec"), namespace)
    reference = None
    timings = {"original": [], "index": []}
    for pair, order in enumerate((("original", "index"), ("index", "original"), ("original", "index")), 1):
        for mode in order:
            reader = source.load_bundle if mode == "original" else namespace["load_bundle"]
            started = perf_counter()
            loaded = reader(payload, Path.cwd())
            audit = source.capacity_binding(loaded)
            timings[mode].append(perf_counter() - started)
            if reference is None:
                reference = (loaded, audit)
            assert reference == (loaded, audit), "consumer evidence or capacity result differs"
            print(pair, mode, round(timings[mode][-1], 4), flush=True)
    result = dict(times=timings, medians={k: statistics.median(v) for k, v in timings.items()},
                  preparation=preparation, index_bytes=sum(r[3].stat().st_size for r in records.values()),
                  evidence_and_audit_equal=True)
    (output / "comparison.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
