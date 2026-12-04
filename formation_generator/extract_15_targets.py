"""Extract a reproducible, diverse 15-target subset without changing source values."""
import copy
import json
from pathlib import Path
import sys

import numpy as np

from load_data import load_problem


def main():
    root = Path(__file__).resolve().parent
    source = root / "data/network_n500_seed770000.json"
    original = json.loads(source.read_text(encoding="utf-8"))
    targets = original["layers"]["T"]
    features = np.asarray([
        [*(original["problem"]["demands"][t][k] for k in ("RT", "IC", "AF")),
         sum(v > 0 for v in original["recon"][i]),
         sum(v > 0 for v in original["strike"][i]),
         *original["pos_target"][i]]
        for i, t in enumerate(targets)
    ], dtype=float)
    # Equal weight after range normalization: demands, connectivity and location.
    span = np.ptp(features, axis=0)
    normalized = (features - features.min(axis=0)) / np.where(span > 0, span, 1)
    selected = [int(np.argmin(((normalized - normalized.mean(axis=0)) ** 2).sum(axis=1)))]
    while len(selected) < 15:
        distance = ((normalized[:, None, :] - normalized[selected][None, :, :]) ** 2).sum(axis=2).min(axis=1)
        distance[selected] = -1
        selected.append(int(np.argmax(distance)))
    selected.sort()
    names = [targets[i] for i in selected]
    result = copy.deepcopy(original)
    result["layers"]["T"] = names
    for key in ("recon", "strike", "pos_target"):
        result[key] = [original[key][i] for i in selected]
    result["task_demands"] = {t: original["task_demands"][t] for t in names}
    result["problem"]["demands"] = {t: original["problem"]["demands"][t] for t in names}
    result["metadata"]["n_targets"] = 15
    result["metadata"]["subset"] = {
        "source_file": source.name,
        "source_n_targets": len(targets),
        "selected_targets": names,
        "source_target_indices_zero_based": selected,
        "method": "Range-normalized RT, IC, AF, recon degree, strike degree, x, y; centroid-nearest first, then farthest-point sampling; original order retained.",
        "retained_own_network": True,
    }
    out = root / "selected_15_targets"
    out.mkdir(exist_ok=True)
    path = out / "network_n500_t15_seed770000.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    prob = load_problem(path)
    assert len(prob.targets) == 15 and len(prob.tasks) == 45
    assert len(prob.net.units) == 500
    assert all(prob.candidates(task) for task in prob.tasks)
    for key in original:
        if key not in {"metadata", "layers", "recon", "strike", "pos_target", "task_demands", "problem"}:
            assert result[key] == original[key], key
    assert result["layers"] == {**original["layers"], "T": names}
    for key in ("recon", "strike", "pos_target"):
        assert result[key] == [original[key][i] for i in selected]
    lines = [
        "# 15 个目标的数据子集", "",
        f"来源：`data/{source.name}`（首份基准实例，原有 58 个目标）。",
        "选取 15 个目标，共 45 个任务；保留全部 500 架飞机及其能力、指控和通信关系，以保留目标的完整关联网络。",
        "目标编号及所有数值沿用原始数据，不重编号、不重新生成、不缩放需求。",
        "按缩放后 RT、IC、AF 需求、侦察/打击候选数、二维位置共 7 项特征做极差归一化；先选最接近均值的目标，再逐次选离已选集合最远的目标，以覆盖不同需求、连接和位置。此选择表示多样性，不代表已验证全部任务可同时优化求解。", "",
        "`task_demands` 为原始需求，`problem.demands` 为原数据中已缩放的实际任务需求。",
        "`recon`、`strike`、`pos_target` 及两个需求字典均已同步截取；`cmd`、`comm` 和我方节点保持完整。",
        "已通过现有 load_problem 加载验证、矩阵维度检查、45 个任务候选非空检查及源数据一致性检查。", "",
        "| 目标 | RT | IC | AF | 侦察候选数 | 打击候选数 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for i in selected:
        lines.append("| " + targets[i] + " | " + " | ".join(str(v) for v in features[i, :5]) + " |")
    lines += ["", "读取方式（在 formation_generator 目录运行）：", "```python",
              "from load_data import load_problem",
              'prob = load_problem("selected_15_targets/network_n500_t15_seed770000.json")', "```", ""]
    (out / "说明.md").write_text("\n".join(lines), encoding="utf-8")
    print(path)
    print("Selected:", ", ".join(names))
    print("Validated: 15 targets, 45 tasks, 500 units; all task candidates nonempty.")


if __name__ == "__main__":
    main()
