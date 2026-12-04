import json
from pathlib import Path

import numpy as np

from kc.chain import Problem
from kc.model import CombatUnit, LayeredNetwork


def load_problem(path):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    units = [
        CombatUnit(uid=u["uid"], label=u["label"], manned=u["manned"], nodes=u["nodes"])
        for u in payload["units"]
    ]
    net = LayeredNetwork(
        units=units,
        targets=payload["layers"]["T"],
        caps=payload["caps"],
        recon=np.asarray(payload["recon"], dtype=float),
        cmd=np.asarray(payload["cmd"], dtype=float),
        strike=np.asarray(payload["strike"], dtype=float),
        comm=np.asarray(payload["comm"], dtype=float),
    ).finalize()
    net.task_demands = payload["task_demands"]
    net.pos_own = np.asarray(payload["pos_own"], dtype=float)
    net.pos_target = np.asarray(payload["pos_target"], dtype=float)
    net.node_order = payload["node_order"]
    net.node_type = payload["node_type"]
    net.params = {layer: np.asarray(values, dtype=float) for layer, values in payload["params"].items()}
    net.repair_count = payload["repair_count"]

    options = payload["problem"]
    prob = Problem.from_network(
        net,
        max_RT=options["max_RT"],
        max_DT=options["max_DT"],
        max_AF=options["max_AF"],
        demands=options["demands"],
        require_ring=options["require_ring"],
        f1_inbound=options["f1_inbound"],
        fatigue=options["fatigue"],
        f3=options["f3"],
    )
    prob.rd_max_d = options["rd_max_d"]
    prob.da_max_d = options["da_max_d"]
    return prob
