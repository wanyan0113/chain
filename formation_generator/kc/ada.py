"""AdAHP: 自适应层次分析法

包含三部分:
  1. 判断矩阵一致性检验
  2. 基于最大扰动项的自适应调整
  3. 层次总排序权重传播
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

# 表 2-7 平均随机一致性指标 RI
RI_TABLE: dict[int, float] = {
    1: 0.0, 2: 0.0, 3: 0.52, 4: 0.89, 5: 1.12, 6: 1.26,
    7: 1.36, 8: 1.41, 9: 1.46, 10: 1.49, 11: 1.52, 12: 1.54,
}

CR_TOLERANCE = 0.1
_EPS = 1e-12


def as_matrix(B) -> np.ndarray:
    # 必须复制: np.asarray 在 dtype 已经是 float 时返回同一个对象,
    # 而 adapt_matrix/adjust_once 会就地改写矩阵 —— 不复制就会把调用方传进来的
    # 原始数据改掉 (实测会把 paper_case.A_MATRIX_PRINTED 原地变成调整后矩阵)。
    M = np.array(B, dtype=float)
    if M.ndim != 2 or M.shape[0] != M.shape[1]:
        raise ValueError(f"判断矩阵必须是方阵, 得到 {M.shape}")
    if np.any(M <= 0):
        raise ValueError("判断矩阵元素必须为正")
    return M


def principal_eigenvector(B) -> tuple[np.ndarray, float]:
    """公式 (2-5): 最大特征值对应的归一化特征向量作为权向量。"""
    M = as_matrix(B)
    vals, vecs = np.linalg.eig(M)
    k = int(np.argmax(vals.real))
    w = np.abs(vecs[:, k].real)
    total = w.sum()
    if total <= _EPS:
        raise np.linalg.LinAlgError("特征向量退化, 无法归一化")
    return w / total, float(vals[k].real)


def consistency_index(B) -> tuple[float, float]:
    """返回 (CI, lambda_max), 公式 (2-2)。"""
    M = as_matrix(B)
    n = M.shape[0]
    _, lam = principal_eigenvector(M)
    return (lam - n) / (n - 1) if n > 1 else 0.0, lam


def consistency_ratio(B) -> float:
    """公式 (2-3): CR = CI / RI。"""
    M = as_matrix(B)
    n = M.shape[0]
    if n <= 2:
        return 0.0
    ci, _ = consistency_index(M)
    ri = RI_TABLE.get(n)
    if ri is None:
        raise ValueError(f"RI 表未覆盖 n={n}, 最大支持 12")
    return ci / ri if ri > 0 else 0.0


def is_consistent(B, tol: float = CR_TOLERANCE) -> bool:
    return consistency_ratio(B) < tol


def _perturbation_map(B: np.ndarray, x: np.ndarray) -> np.ndarray:
    """公式 (2-10): delta_ij = b_ij * x_j / x_i。"""
    return B * x[None, :] / x[:, None]


def _candidates(B: np.ndarray) -> list[tuple[int, int]]:
    """按扰动幅度降序给出可调整的上三角位置
    """
    n = B.shape[0]
    x, _ = principal_eigenvector(B)
    delta = _perturbation_map(B, x)
    out: list[tuple[float, int, int]] = []
    for i in range(n):
        for j in range(i + 1, n):
            d = delta[i, j]
            if d <= 0:
                continue
            score = abs(float(np.log(d)))
            if score < 1e-9:
                continue
            # 只有能把元素往 1 的方向拉动的调整才有效
            if B[i, j] <= 1.0 + 1e-9 and B[j, i] <= 1.0 + 1e-9:
                continue
            out.append((score, i, j))
    out.sort(reverse=True)
    return [(i, j) for _, i, j in out]


def adjust_once(B) -> tuple[np.ndarray, int, int]:
    """执行一次自适应调整 (步骤 4)。返回 (新矩阵, i, j)。

    规则: 取扰动最大的位置 (i, j), 记 b = B[i, j]
      - b > 1: b 减 1, 对称位置取倒数
      - b < 1: 对称位置 B[j, i] 减 1, b 取其倒数
    """
    M = as_matrix(B)
    for i, j in _candidates(M):
        if M[i, j] > 1.0:
            new = M[i, j] - 1.0
            if new <= _EPS:
                continue
            M[i, j] = new
            M[j, i] = 1.0 / new
            return M, i, j
        if M[j, i] > 1.0:
            new = M[j, i] - 1.0
            if new <= _EPS:
                continue
            M[j, i] = new
            M[i, j] = 1.0 / new
            return M, i, j
    return M, -1, -1


@dataclass
class AdjustResult:
    matrix: np.ndarray
    cr_history: list[float]
    steps: int
    changed: list[tuple[int, int]]

    @property
    def converged(self) -> bool:
        return self.cr_history[-1] < CR_TOLERANCE


def adapt_matrix(B, max_iter: int = 100) -> AdjustResult:
    """论文 2.2.2 节步骤 (1)-(5): 循环调整直至 CR < 0.1。"""
    M = as_matrix(B)
    history = [consistency_ratio(M)]
    changed: list[tuple[int, int]] = []
    if history[0] < CR_TOLERANCE:
        return AdjustResult(M, history, 0, changed)

    for _ in range(max_iter):
        M, i, j = adjust_once(M)
        if i < 0:
            break
        changed.append((i, j))
        cr = consistency_ratio(M)
        history.append(cr)
        if cr < CR_TOLERANCE:
            return AdjustResult(M, history, len(changed), changed)

    return AdjustResult(M, history, len(changed), changed)


@dataclass
class IndicatorNode:
    """指标树节点。matrix 描述 children 两两比较, 叶子节点 matrix 为 None。"""

    name: str
    matrix: Sequence[Sequence[float]] | None = None
    children: list["IndicatorNode"] = field(default_factory=list)
    weight: float = 1.0

    def is_leaf(self) -> bool:
        return len(self.children) == 0


@dataclass
class HierarchicalResult:
    weights: dict[str, float]
    local_cr: dict[str, float]
    total_cr: float
    adjusted: dict[str, AdjustResult]


def hierarchical_weights(root: IndicatorNode, adaptive: bool = True) -> HierarchicalResult:
    """公式 (2-4): 层次总排序及其一致性检验。"""
    weights: dict[str, float] = {}
    local_cr: dict[str, float] = {}
    adjusted: dict[str, AdjustResult] = {}
    # 总一致性率 = sum(a_j * CI_j) / sum(a_j * RI_j)
    num = 0.0
    den = 0.0

    def walk(node: IndicatorNode) -> None:
        nonlocal num, den
        if node.is_leaf():
            weights[node.name] = node.weight
            return

        if node.matrix is None:
            raise ValueError(f"非叶节点 {node.name} 缺少成对比较矩阵")

        M = as_matrix(node.matrix)
        key = node.name
        if adaptive:
            res = adapt_matrix(M)
            adjusted[key] = res
            M = res.matrix
            if not res.converged:
                raise RuntimeError(f"{node.name} 的判断矩阵未能收敛到 CR<0.1")
        cr = consistency_ratio(M)
        local_cr[key] = cr

        pri, _ = principal_eigenvector(M)
        if len(pri) != len(node.children):
            raise ValueError(f"{node.name} 矩阵阶数 {len(pri)} 与子指标数 {len(node.children)} 不符")

        n = M.shape[0]
        ci, _ = consistency_index(M)
        ri = RI_TABLE.get(n, 0.0)
        for child, w in zip(node.children, pri):
            child.weight = node.weight * float(w)
            num += node.weight * w * ci
            den += node.weight * w * ri
            walk(child)

    root.weight = 1.0
    walk(root)
    return HierarchicalResult(
        weights=weights,
        local_cr=local_cr,
        total_cr=num / den if den > _EPS else 0.0,
        adjusted=adjusted,
    )
