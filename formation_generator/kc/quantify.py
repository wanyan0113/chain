"""节点能力量化: 指标归一化 + AdAHP 加权 (论文 2.2.1 / 2.2.2 / 4.1.1 节)。

论文 4.1.1 明确说明的处理规则:
  - 区间型参数(光谱覆盖范围、传输频率) -> 取上下限之差
  - 接收灵敏度(取值为负) -> 取相反数
  - 射击精度(CEP, 越小越好) -> 取倒数
  - 其余参数 -> 最大-最小归一化, 公式 (4-1)
  - 能力值 = sum(w_i * x'_i), 取值 [0,1]

论文没有逐条说明"空间分辨率/空间准确度/光谱分辨率/光谱准确度"这类成本型参数的
具体变换方式, 因此这里保留 cost_mode 开关, 由 verify 环节用图 4-4 反推出的能力值
作为靶子确定哪一种与原文一致。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import paper_case as pc
from .ada import IndicatorNode, hierarchical_weights

COST_MODES = ("reciprocal", "negate", "invert", "as_benefit")


def _to_scalar(v):
    if isinstance(v, (tuple, list)) and len(v) == 2:
        return float(abs(v[1] - v[0]))
    return float(v)


def build_raw(layer: str) -> tuple[list[str], np.ndarray]:
    table = {"R": pc.R_RAW, "D": pc.D_RAW, "A": pc.A_RAW, "C": pc.C_RAW}[layer]
    nodes = {"R": pc.R_NODES, "D": pc.D_NODES, "A": pc.A_NODES, "C": pc.C_NODES}[layer]
    return list(nodes), np.array([[_to_scalar(v) for v in row] for row in table], dtype=float)


def build_indicator_tree(layer: str) -> IndicatorNode:
    if layer == "R":
        space = IndicatorNode("空间特征", pc.R_MATRIX_SPACE, [
            IndicatorNode(pc.R_INDICATORS[0]), IndicatorNode(pc.R_INDICATORS[1]),
            IndicatorNode(pc.R_INDICATORS[2])])
        spec = IndicatorNode("光谱特征", pc.R_MATRIX_SPECTRAL, [
            IndicatorNode(pc.R_INDICATORS[3]), IndicatorNode(pc.R_INDICATORS[4]),
            IndicatorNode(pc.R_INDICATORS[5])])
        return IndicatorNode("侦察感知能力", pc.R_MATRIX_TOP, [space, spec])
    if layer == "D":
        info = IndicatorNode("信息处理能力", pc.D_MATRIX_INFO,
                             [IndicatorNode(n) for n in pc.D_INDICATORS[:5]])
        cog = IndicatorNode("认知状态")
        return IndicatorNode("决策指控能力", pc.D_MATRIX_TOP, [info, cog])
    if layer == "A":
        return IndicatorNode("火力打击能力", pc.A_MATRIX,
                             [IndicatorNode(n) for n in pc.A_INDICATORS])
    if layer == "C":
        return IndicatorNode("通信能力", pc.C_MATRIX,
                             [IndicatorNode(n) for n in pc.C_INDICATORS])
    raise ValueError(f"未知层 {layer}")


def directions(layer: str) -> list[str]:
    return {"R": pc.R_DIRECTIONS, "D": pc.D_DIRECTIONS,
            "A": pc.A_DIRECTIONS, "C": pc.C_DIRECTIONS}[layer]


def weights_for(layer: str) -> tuple[np.ndarray, dict]:
    """返回该层各底层指标的组合权重, 以及 AdAHP 的调整记录。"""
    root = build_indicator_tree(layer)
    res = hierarchical_weights(root, adaptive=True)
    names = {"R": pc.R_INDICATORS, "D": pc.D_INDICATORS,
             "A": pc.A_INDICATORS, "C": pc.C_INDICATORS}[layer]
    w = np.array([res.weights[n] for n in names], dtype=float)
    return w, {"local_cr": res.local_cr, "total_cr": res.total_cr,
               "adjusted": {k: v.matrix for k, v in res.adjusted.items()},
               "steps": {k: v.steps for k, v in res.adjusted.items()},
               "cr_history": {k: v.cr_history for k, v in res.adjusted.items()}}


def normalize(raw: np.ndarray, dirs: list[str], cost_mode: str = "reciprocal") -> np.ndarray:
    """公式 (4-1) 最大-最小归一化, 成本型参数按 cost_mode 先做变换。"""
    X = raw.copy().astype(float)
    for j, d in enumerate(dirs):
        col = X[:, j]
        if d == "negate":
            col = -col
        elif d == "reciprocal":
            col = 1.0 / col
        elif d == "cost" and cost_mode == "reciprocal":
            col = 1.0 / col
        elif d == "cost" and cost_mode == "negate":
            col = -col
        # cost + invert: 保持原值, 归一化后再翻转
        lo, hi = col.min(), col.max()
        norm = np.full_like(col, 0.5) if hi - lo < 1e-15 else (col - lo) / (hi - lo)
        if d == "cost" and cost_mode == "invert":
            norm = 1.0 - norm
        X[:, j] = norm
    return X


def weight_by_method(B, method: str = "eigen") -> np.ndarray:
    """同一批成对比较权重, 三种经典求法 + 一种"不调整直接用原矩阵"。

    论文 4.1.1 步骤(5) 提到算术平均/几何平均/特征值三种方法并声明采用特征值法,
    但没有给出对比数据。本函数用于把"我们试过哪种都不对"变成可出示的证据表。
    """
    M = np.asarray(B, dtype=float)
    n = M.shape[0]
    if method == "no_adjust_eigen":
        v = np.abs(np.linalg.eig(M)[1][:, int(np.argmax(np.linalg.eig(M)[0].real))].real)
        return v / v.sum()
    if method == "geometric":
        v = np.prod(M, axis=1) ** (1.0 / n)
        return v / v.sum()
    if method == "arithmetic":
        cols = M / M.sum(axis=0, keepdims=True)
        v = cols.mean(axis=1)
        return v / v.sum()
    if method == "eigen":
        from .ada import adapt_matrix, principal_eigenvector
        return principal_eigenvector(adapt_matrix(M).matrix)[0]
    raise ValueError(f"未知方法 {method}")


WEIGHT_METHODS = ("eigen", "no_adjust_eigen", "geometric", "arithmetic")


@dataclass
class QuantifyResult:
    layer: str
    nodes: list[str]
    weights: np.ndarray
    caps: dict[str, float]
    meta: dict


def quantify_raw(layer: str, raw: np.ndarray,
                 cost_mode: str = "as_benefit") -> tuple[QuantifyResult, np.ndarray]:
    """对任意一批底层指标参数做 AdAHP 加权量化, 返回 (结果骨架, 逐节点能力值向量)。

    默认口径与项目已验证的 as_benefit 一致 (README 关键口径第 2 条);
    调用方要么显式传 cost_mode, 要么就应当拿到同一个默认值, 不留"漏传即换口径"的坑。
    """
    w, meta = weights_for(layer)
    X = normalize(np.asarray(raw, dtype=float), directions(layer), cost_mode=cost_mode)
    vals = X @ w
    return QuantifyResult(layer, [], w, {}, meta), vals


def quantify_layer(layer: str, cost_mode: str = "as_benefit") -> QuantifyResult:
    nodes, raw = build_raw(layer)
    res, vals = quantify_raw(layer, raw, cost_mode)
    res.nodes = nodes
    res.caps = {n: float(v) for n, v in zip(nodes, vals)}
    return res


def quantify_all(cost_mode: str = "as_benefit") -> dict[str, QuantifyResult]:
    return {L: quantify_layer(L, cost_mode) for L in ("R", "D", "A", "C")}
