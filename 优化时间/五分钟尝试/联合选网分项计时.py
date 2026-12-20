"""Time the existing joint stage on retained inputs without modifying the Run."""
import argparse
import hashlib
import inspect
import json
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from workflow_tools import formation_native


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(args.run.resolve()) or output.exists():
        parser.error("use a fresh output directory outside the retained Run")
    commit = json.loads((args.run / "commit.json").read_bytes())

    def payload(stage):
        return args.run / commit["stages"][stage]["revision"] / "payload"

    previous = payload("joint_network")
    settings = json.loads((previous / "search_config.json").read_bytes())
    tasks = commit["experiment_definition"]["tasks"]
    source = inspect.getsource(formation_native.joint)
    execution = {}
    checkpoints = {}

    def mark(name):
        checkpoints[name] = perf_counter()

    def read_time(name, function, *values):
        start = perf_counter()
        try:
            return function(*values)
        finally:
            execution[name] = execution.get(name, 0) + perf_counter() - start

    replacements = {
        "    scenes=[]": "    mark('load')\n    scenes=[]",
        "    scene,mapping=shared_scene": "    mark('prepare')\n    scene,mapping=shared_scene",
        "    best,stats=optimize": "    mark('search')\n    best,stats=optimize",
        "    require(best is not None": "    mark('audit')\n    require(best is not None",
        "    net=network": "    mark('export')\n    net=network",
        "    return stats": "    mark('end')\n    return stats",
        "parse((Path(native)/'team_report.json').read_bytes())": "read_time('native_read_decode', lambda p: parse(p.read_bytes()), Path(native)/'team_report.json')",
        "parse((Path(scored)/'candidates.json').read_bytes())": "read_time('score_read_decode', lambda p: parse(p.read_bytes()), Path(scored)/'candidates.json')",
        "file_hash(Path(native)/'team_report.json')": "read_time('native_file_hash', file_hash, Path(native)/'team_report.json')",
    }
    for old, new in replacements.items():
        if source.count(old) != 1:
            raise RuntimeError(f"Joint source changed around {old!r}")
        source = source.replace(old, new)
    namespace = dict(vars(formation_native), mark=mark, read_time=read_time)
    exec(compile(source, "<joint timing probe>", "exec"), namespace)
    namespace["joint"](
        tasks, [payload(f"task/{task}/native") for task in tasks],
        [payload(f"task/{task}/score") for task in tasks],
        output, settings["max_network_search_nodes"], resource_check=settings["resource_check"],
    )
    names = tuple(checkpoints)
    intervals = {a: checkpoints[b] - checkpoints[a] for a, b in zip(names, names[1:])}
    diagnostics = "resource_check_diagnostics.json"
    files = {p.name for p in output.iterdir()}
    assert files == {p.name for p in previous.iterdir() if p.is_file()}
    checked = sorted(files - {diagnostics, "manifest.json"})
    for directory in (previous, output):
        manifest = json.loads((directory / "manifest.json").read_bytes())
        assert set(manifest) == files - {"manifest.json"}
        for name, digest in manifest.items():
            assert hashlib.sha256((directory / name).read_bytes()).hexdigest() == digest, name
    for name in checked:
        assert (previous / name).read_bytes() == (output / name).read_bytes(), name
    result = dict(
        stages=intervals, load_subtimings=execution, equal_files=checked,
        run_id=commit["run_id"], budget=settings["max_network_search_nodes"],
        source_sha256=hashlib.sha256(Path(formation_native.__file__).read_bytes()).hexdigest(),
    )
    (output / "stage-timing.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
