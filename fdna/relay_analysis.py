"""Opt-in planning analysis over a committed formation run. No discovery of plan files."""
import argparse
from collections import defaultdict
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import time

from .engine import evaluate, _receiver_terms
from .generation_network import NetworkGenerator


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(items):
    result = {}
    for key, value in items:
        require(key not in result, f"重复字段 {key}")
        result[key] = value
    return result


def decode(data):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def matching(data, expected):
    require(digest(data) == expected, "归档摘要不一致")
    return decode(data)


def confined(root, relative):
    require(isinstance(relative, str) and relative and ":" not in relative, "invalid archive reference")
    path = Path(relative)
    require(not path.anchor and ".." not in path.parts, "invalid archive path")
    target = (root / path).resolve(strict=True)
    require(target.is_relative_to(root), "archive path escapes run")
    return target


def extract(root):
    root = Path(root).resolve(strict=True)
    ref = decode(confined(root, "commit.json").read_bytes())["final"]
    manifest = matching(confined(root, ref["path"]).read_bytes(), ref["sha256"])
    integrity = manifest["execution_integrity"]
    require(integrity["required_stages_complete"] and integrity["evidence_verified"]
            and not integrity["blockers"] and "final_report" in manifest["stages"], "基础运行未通过")
    hashes = {}

    def read(stage, name):
        rec = manifest["stages"][stage]
        folder = confined(root, rec["revision"])
        pub = matching(confined(folder, "publication_manifest.json").read_bytes(), rec["publication_sha256"])
        hashes[stage + "/" + name] = pub["files"][name]["sha256"]
        return matching(confined(folder, name).read_bytes(), hashes[stage + "/" + name])

    chains = read("joint_network", "payload/selected_chains.json")["chains"]
    scene = read("joint_network", "payload/resource_scene.json")
    aliases = unique((a["id"], a["attributes"]["physical_id"]) for a in scene["artifacts"])
    side = read("task_output_structure", "payload/sidecar.json")
    nodes = unique((n["id"], n) for n in side["outputs"])
    network = read("task_output_structure", "payload/network.json")
    config = read("se_generation", "config/simulation_config.json")
    model = read("fit_and_publish", "payload/base/fitted_models/normal.json")
    scenario = read("fit_and_publish", "payload/base/nominal_root_scenario.json")
    messages = {}
    for chain_id, chain in chains.items():
        for index, msg in enumerate(chain["execution"]["messages"]):
            messages[chain_id, index] = msg
    transfers = []
    for e in side["dependency_reviews"]:
        chain = e["chain_id"]
        m = messages.pop((chain, e["message_index"]))
        path = [m["from_member"], *m["route"]["via"], m["to_member"]]
        ids = [aliases[x] for x in path]
        require(e["review_status"] == "approved_assumption" and e["physical_path"] == ids
                and e["path"] == path and chains[chain]["task"] == e["task_id"], e["id"])
        for end, alias in (("feeder",path[0]), ("receiver",path[-1])):
            node = nodes[e[end]]
            require(node["chain_id"] == chain and node["artifact_id"] == alias
                    and node["physical_id"] == aliases[alias], e["id"])
        times = [Decimal(str(m[k])) * 1000 for k in ("start_s", "end_s")]
        require(all(t.is_finite() and t == int(t) for t in times), "时间精度")
        start, stop = map(int, times)
        if e["classification"] == "internal_handoff":
            require(len(ids) == 2 and ids[0] == ids[1] and start == stop, "内部交接冲突")
            device = None
        else:
            require(e["classification"] == "relayed" and len(ids) == 3 and start < stop
                    and path[1].startswith("C"), "未知路径")
            device = ids[1]
        transfers.append(dict(id=e["id"], task=e["task_id"], feeder=e["feeder"], receiver=e["receiver"],
                              device=device, start_ms=start, end_ms=stop, physical_path=ids,
                              chain=chain, ordinal=e["message_index"], source=e["source"]))
    pairs = {(t["feeder"], t["receiver"]) for t in transfers}
    require(not messages and len(pairs) == len(transfers) == len({t["id"] for t in transfers}), "重复或遗漏交接")
    for graph in (network, model):
        require(len(graph["edges"]) == len(pairs) and pairs == {(e["feeder"],e["receiver"]) for e in graph["edges"]}, "供给边不一致")
    return dict(manifest=ref, hashes=hashes, network=network, config=config, model=model,
                scenario=scenario, transfers=transfers)


def resolve(transfers, curves):
    devices = {t["device"] for t in transfers if t["device"] is not None}
    if curves is None:
        return {(t["feeder"],t["receiver"]): 1 for t in transfers}
    require(isinstance(curves,dict) and set(curves)==devices, f"设备须完整匹配 {sorted(devices)}")
    used = set()
    for device, spans in curves.items():
        require(isinstance(spans,list) and spans, device)
        prev = 0
        for span in spans:
            require(isinstance(span,list) and len(span)==3, device)
            lo,hi,value = span
            require(type(lo) is int and type(hi) is int and prev<=lo<hi, f"{device} 时间冲突")
            require(type(value) in (float,int) and 0<=value<=1, f"{device} 保留率越界")
            prev = hi
    rates = {}
    for t in transfers:
        device = t["device"]
        value = 1
        if device is not None:
            matches = [(i,v) for i,(lo,hi,v) in enumerate(curves[device])
                       if lo<=t["start_ms"] and t["end_ms"]<=hi]
            require(len(matches)==1, f"{device} 未完整覆盖 {t['id']}")
            index,value = matches[0]
            used.add((device,index))
        rates[t["feeder"],t["receiver"]] = value
    require(len(used)==sum(map(len,curves.values())), "存在未匹配的区间")
    return rates


class Analysis:
    def __init__(self, bundle):
        self.data = bundle
        config = bundle["config"]
        self.gen = NetworkGenerator(dict(format_version="1.0",basis="fixed plan",**bundle["network"]),config["mechanism"])
        profiles = {n["node_id"]:n for n in config["node_profiles"]}
        self.conditions = {n:dict(C=profiles[n]["profile"]["intrinsic_condition"],
                                  M=profiles[n]["task_condition"], E=config["condition_groups"]["normal"])
                           for n in self.gen.receivers}
        self.roots = {n:profiles[n]["profile"]["root_se"] for n in self.gen.roots}
        self.incoming = defaultdict(list)
        for edge in bundle["model"]["edges"]:
            self.incoming[edge["receiver"]].append(edge)
        self.previous = None

    def run(self, curves=None, incremental=False):
        rates = resolve(self.data["transfers"],curves)
        changed = set(self.gen.receivers)
        if incremental and self.previous:
            prior, g, f = self.previous
            g, f = g.copy(), f.copy()
            changed = set()
            for node in self.gen.order:
                if any(p in changed or rates[p,node]!=prior[p,node] for p in self.gen._incoming[node]):
                    changed.add(node)
                    g[node] = self.gen._receive(node,g,rates,condition_values=self.conditions[node])["receiver_se_clean"]
                    f[node],_,_,_,blocked = _receiver_terms(self.incoming[node],f,rates)
                    require(not blocked,node)
        else:
            g = self.gen.evaluate(self.roots,condition_values_by_node=self.conditions,
                                  relay_factors=rates)["node_values_clean"]
            edges = [dict(feeder=p,receiver=n,retained_fraction=v) for (p,n),v in rates.items()]
            result = evaluate(self.data["model"],self.data["scenario"],
                              edge_intervention=dict(basis="fixed planning simulation",edges=edges))
            require(result["status"]=="complete","FDNA 阻断")
            f = {n["id"]:n["value"] for n in result["nodes"]}
        require(set(g)==set(f) and all(math.isfinite(v) for v in [*g.values(),*f.values()]),"节点结果不完整")
        self.previous = rates,g.copy(),f.copy()
        return dict(generator=g,fdna=f,recomputed=sorted(changed),
                    messages=[dict(id=t["id"],rate=rates[t["feeder"],t["receiver"]],
                                   **{k:dict(sent=values[t["feeder"]],received=values[t["feeder"]]*rates[t["feeder"],t["receiver"]])
                                      for k,values in (("generator",g),("fdna",f))}) for t in self.data["transfers"]])


def result_digest(record):
    """Hash all JSON fields except the digest itself, including execution order."""
    content = {k: v for k, v in record.items() if k != "result_sha256"}
    return digest(json.dumps(content, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode("utf-8"))


def publish(path, value):
    payload = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with stream:
            stream.write(payload)
        os.link(stream.name, path)
    finally:
        Path(stream.name).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description="固定规划通信仿真，仅读取已发布基线")
    parser.add_argument("run",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--plan",type=Path,action="append",default=[])
    parser.add_argument("--incremental",action="store_true")
    args=parser.parse_args()
    require(not args.output.resolve().is_relative_to(args.run.resolve()),"输出须独立于原始归档")
    bundle=extract(args.run)
    session=Analysis(bundle)
    baseline=session.run()
    results={}
    for path in args.plan:
        require(path.stem not in results,"方案重名")
        raw=path.read_bytes()
        spec=decode(raw)
        require(isinstance(spec,dict) and set(spec)=={"curves"} and isinstance(spec["curves"],dict),"须显式提供 curves")
        start=time.perf_counter()
        result=session.run(spec["curves"],args.incremental)
        delta={k:{n:v-baseline[k][n] for n,v in result[k].items()} for k in ("generator","fdna")}
        results[path.stem]=dict(sha256=digest(raw),plan=spec,seconds=time.perf_counter()-start,
                                result=result,delta_from_baseline=delta)
    # Results enter the mapping only after the corresponding run succeeded.
    record = dict(format_version="relay-analysis-1.0", incremental=args.incremental,
                  plan_order=list(results), scope="fixed synthetic planning only",
                  source=bundle, baseline=baseline, plans=results)
    record["result_sha256"] = result_digest(record)
    publish(args.output, record)


if __name__=="__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise SystemExit(f"relay analysis failed: {exc}") from exc
