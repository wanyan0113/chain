import argparse
import json
from pathlib import Path

import numpy as np

from kc.chain import Problem
from kc.generator import FormationConfig, auto_targets, generate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--units", type=int, default=500)
    parser.add_argument("--seed", type=int, default=770000)
    parser.add_argument("--scale", type=float, default=0.7)
    parser.add_argument("--mode", choices=("capability", "equipment"), default="capability")
    parser.add_argument("--out", type=Path, default=Path("data/network_n500_seed770000.json"))
    args = parser.parse_args()

    cfg = FormationConfig(n_units=args.units, seed=args.seed, param_mode=args.mode)
    net = generate(cfg)
    demands = {
        target: {kind: round(value * args.scale, 2) for kind, value in row.items()}
        for target, row in net.task_demands.items()
    }
    prob = Problem.from_network(
        net,
        max_RT=150.0,
        max_DT=80.0,
        max_AF=120.0,
        demands=demands,
    )

    payload = {
        "metadata": {
            "n_units": args.units,
            "n_targets": auto_targets(args.units),
            "seed": args.seed,
            "demand_scale": args.scale,
            "param_mode": args.mode,
            "matrix_layout": {
                "recon": "target x R",
                "cmd": "A x D",
                "strike": "target x A",
                "comm": "(R+D+A) x C",
            },
        },
        "units": [
            {"uid": u.uid, "label": u.label, "manned": u.manned, "nodes": u.nodes}
            for u in net.units
        ],
        "layers": {name: getattr(net, name) for name in ("R", "D", "A", "C", "T")},
        "node_order": net.node_order,
        "node_type": net.node_type,
        "caps": net.caps,
        "recon": net.recon.tolist(),
        "cmd": net.cmd.tolist(),
        "strike": net.strike.tolist(),
        "comm": net.comm.tolist(),
        "pos_own": net.pos_own.tolist(),
        "pos_target": net.pos_target.tolist(),
        "task_demands": net.task_demands,
        "params": {layer: values.tolist() for layer, values in net.params.items()},
        "repair_count": net.repair_count,
        "problem": {
            "demands": prob.demands,
            "max_RT": prob.max_RT,
            "max_DT": prob.max_DT,
            "max_AF": prob.max_AF,
            "rd_max_d": prob.rd_max_d,
            "da_max_d": prob.da_max_d,
            "require_ring": prob.require_ring,
            "f1_inbound": prob.f1_inbound,
            "fatigue": prob.fatigue,
            "f3": prob.f3,
        },
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(args.out)


if __name__ == "__main__":
    main()
