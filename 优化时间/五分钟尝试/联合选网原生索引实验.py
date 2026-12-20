"""Isolated joint-stage index benchmark on accepted native reports."""
import argparse
import inspect
import json
from pathlib import Path
import statistics
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from workflow_tools import formation_native as native


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run, output = args.run.resolve(), args.output.resolve()
    if output.is_relative_to(run) or output.exists():
        parser.error("use a new output directory outside the retained Run")
    output.mkdir(parents=True)
    authority = (run / "commit.json").read_bytes()
    commit = native.parse(authority)
    tasks = commit["experiment_definition"]["tasks"]

    def revision(stage):
        return run / commit["stages"][stage]["revision"]

    indexes = {}
    for task in tasks:
        stage = f"task/{task}/native"
        parent = revision(stage)
        manifest = parent / "publication_manifest.json"
        assert native.file_hash(manifest) == commit["stages"][stage]["publication_sha256"]
        released = native.parse(manifest.read_bytes())["files"]
        report_path = parent / "payload/team_report.json"
        raw = report_path.read_bytes()
        import hashlib
        digest = hashlib.sha256(raw).hexdigest()
        assert digest == released["payload/team_report.json"]["sha256"]
        report = native.parse(raw)
        index = dict(
            task=task,
            report_sha256=digest,
            input_snapshot={k: report["input_snapshot"][k] for k in ("scene", "mapping")},
            candidates=list(report["candidates"]),
            candidate_search_complete=report["candidate_search_complete"],
        )
        del raw, report
        path = output / f"index-{task}.json"
        path.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        indexes[task] = (path, native.file_hash(path), digest)

    def read_index(task, directory):
        path, digest, report_digest = indexes[task]
        raw = path.read_bytes()
        import hashlib
        assert hashlib.sha256(raw).hexdigest() == digest
        record = native.parse(raw)
        assert record["task"] == task and record["report_sha256"] == report_digest
        assert (Path(directory) / "team_report.json").resolve() == (
            revision(f"task/{task}/native") / "payload/team_report.json"
        ).resolve()
        assert native.file_hash(Path(directory) / "team_report.json") == report_digest
        return record

    source = inspect.getsource(native.joint)
    old = "report=parse((Path(native)/'team_report.json').read_bytes())"
    assert source.count(old) == 1
    namespace = dict(vars(native), read_index=read_index)
    exec(compile(source.replace(old, "report=read_index(task,native)"), "<joint-index-experiment>", "exec"), namespace)
    previous = revision("joint_network") / "payload"
    settings = native.parse((previous / "search_config.json").read_bytes())
    times = {"original": [], "index": []}
    checked = sorted(p.name for p in previous.iterdir() if p.is_file() and p.name not in (
        "manifest.json", "resource_check_diagnostics.json"
    ))
    for pair, modes in enumerate((("original", "index"), ("index", "original"), ("original", "index")), 1):
        for mode in modes:
            target = output / f"{pair}-{mode}"
            function = native.joint if mode == "original" else namespace["joint"]
            start = perf_counter()
            function(tasks, [revision(f"task/{t}/native") / "payload" for t in tasks],
                     [revision(f"task/{t}/score") / "payload" for t in tasks],
                     target, settings["max_network_search_nodes"], resource_check=settings["resource_check"])
            elapsed = perf_counter() - start
            for name in checked:
                assert (target / name).read_bytes() == (previous / name).read_bytes(), name
            times[mode].append(elapsed)
            print(pair, mode, round(elapsed, 4), flush=True)
    assert (run / "commit.json").read_bytes() == authority
    result = dict(times=times, medians={k: statistics.median(v) for k, v in times.items()},
                  equal_files=checked, index_bytes=sum(p.stat().st_size for p, _, _ in indexes.values()))
    (output / "comparison.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
