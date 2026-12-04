"""分层超图作战网络的数据结构与关系查询


    recon   A1: (nT, nR)  行=敌方目标, 列=我方侦察节点, 值=该侦察节点能力(0 表示无关系)
    cmd     A2: (nA, nD)  行=武器打击节点, 列=决策指控节点
    strike  A3: (nT, nA)  行=敌方目标, 列=武器打击节点
    comm    A4: (nR+nD+nA, nC)  行按 R,D,A 顺序拼接, 列=通信链路节点(超边)

论文把"超边"写在列上、"被连接节点"写在行上, 这里保持同样朝向, 便于和原文逐格比对。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import numpy as np

LAYERS = ("R", "D", "A", "C", "T")


@dataclass
class CombatUnit:
    """一个我方作战单元 (一架飞机), 对应一条层间超边。"""

    uid: int
    label: str
    manned: bool
    nodes: dict[str, str] = field(default_factory=dict)  # layer -> node id


@dataclass
class LayeredNetwork:
    units: list[CombatUnit]
    targets: list[str]
    caps: dict[str, float]
    recon: np.ndarray
    cmd: np.ndarray
    strike: np.ndarray
    comm: np.ndarray

    # ---- 索引, 构造后由 finalize() 填充 ----
    R: list[str] = field(default_factory=list)
    D: list[str] = field(default_factory=list)
    A: list[str] = field(default_factory=list)
    C: list[str] = field(default_factory=list)
    T: list[str] = field(default_factory=list)
    node_of_unit: dict[int, list[str]] = field(default_factory=dict)
    unit_of: dict[str, int] = field(default_factory=dict)
    manned: dict[int, bool] = field(default_factory=dict)


    task_demands: dict[str, dict[str, float]] = field(default_factory=dict)
    params: dict[str, np.ndarray] = field(default_factory=dict)
    node_type: dict[str, str] = field(default_factory=dict)
    node_order: list[str] = field(default_factory=list)
    pos_own: np.ndarray | None = None
    pos_target: np.ndarray | None = None
    layer_target_deviation: int = 0
    repair_count: int = 0

    def finalize(self) -> "LayeredNetwork":
        self.R = [u.nodes["R"] for u in self.units if "R" in u.nodes]
        self.D = [u.nodes["D"] for u in self.units if "D" in u.nodes]
        self.A = [u.nodes["A"] for u in self.units if "A" in u.nodes]
        self.C = [u.nodes["C"] for u in self.units if "C" in u.nodes]
        self.T = list(self.targets)
        self.node_of_unit = {u.uid: sorted(v for _, v in u.nodes.items()) for u in self.units}
        self.unit_of = {}
        for u in self.units:
            for nid in u.nodes.values():
                self.unit_of[nid] = u.uid
        self.manned = {u.uid: u.manned for u in self.units}
        self._check_shapes()
        return self

    def _check_shapes(self) -> None:
        nR, nD, nA, nC, nT = len(self.R), len(self.D), len(self.A), len(self.C), len(self.T)
        expect = {
            "recon": (nT, nR),
            "cmd": (nA, nD),
            "strike": (nT, nA),
            "comm": (nR + nD + nA, nC),
        }
        for name, shape in expect.items():
            got = getattr(self, name).shape
            if got != shape:
                raise ValueError(f"{name} 矩阵形状 {got} 与节点数不符, 应为 {shape}")

    # ---- 基本索引 ----
    @property
    def x_nodes(self) -> list[str]:
        """通信层里作为行出现的节点: R, D, A 依次拼接。"""
        return self.R + self.D + self.A

    def idx(self, nodes: list[str], pool: list[str]) -> list[int]:
        pos = {n: i for i, n in enumerate(pool)}
        return [pos[n] for n in nodes]

    # ---- 0-1 关系掩码 ----
    def recon_mask(self) -> np.ndarray:
        """(nR, nD 无关) -> (nR, nT)"""
        return (self.recon.T > 0)

    def cmd_mask(self) -> np.ndarray:
        """(nD, nA)"""
        return (self.cmd.T > 0)

    def strike_mask(self) -> np.ndarray:
        """(nA, nT)"""
        return (self.strike.T > 0)

    def comm_mask(self) -> np.ndarray:
        """(nR+nD+nA, nC)"""
        return self.comm > 0

    # ---- 单点查询 ----
    def recon_nodes_for(self, t: str) -> list[str]:
        i = self.T.index(t)
        return [r for j, r in enumerate(self.R) if self.recon[i, j] > 0]

    def strike_nodes_for(self, t: str) -> list[str]:
        i = self.T.index(t)
        return [a for j, a in enumerate(self.A) if self.strike[i, j] > 0]

    def commanded_by(self, d: str) -> list[str]:
        i = self.D.index(d)
        return [a for j, a in enumerate(self.A) if self.cmd[j, i] > 0]

    def commands_over(self, a: str) -> list[str]:
        j = self.A.index(a)
        return [d for i, d in enumerate(self.D) if self.cmd[j, i] > 0]

    def comm_channels_of(self, x: str) -> list[str]:
        i = self.x_nodes.index(x)
        return [c for j, c in enumerate(self.C) if self.comm[i, j] > 0]

    def relays(self, x: str, y: str) -> tuple[float, list[str]]:
        """这一段通信实际经过的通信链路节点, 对应论文 2.2.3(4) 的三种情况。

        d=1 同作战单元, 不经中继; d=2 两者共同连接的 C, 编号取最小那个 (原文也只写一个);
        d=3 需要两个 C, 但中继身份不是决策变量, 这里按 C 层编号顺序在 x 侧与
        y 侧各取一个 (任意两个 C 之间可直连)。任一侧没有可用 C 时返回空表,
        那就是 strict 口径下的真断链。
        """
        d = float(self.comm_dist(x, y))
        if d <= 1:
            return d, []
        ch_x, ch_y = self.comm_channels_of(x), self.comm_channels_of(y)
        if d == 2:
            shared = [c for c in ch_x if c in set(ch_y)]
            return d, shared[:1]
        if not ch_x or not ch_y:
            return d, []
        return d, [ch_x[0], ch_y[0]]

    # ---- 通信链路长度 (论文 2.4.3 节三条规定) ----
    def _dist_full(self, strict: bool = False) -> tuple[list[str], np.ndarray]:
        """一次性算出 x_nodes 内部的距离矩阵并缓存。

        论文规定: 同一作战单元 d=1; 不同单元但共用一条通信超边 d=2;
        其余需经两个通信中继 d=3。strict 下把"确实无法中继"的配对记为 inf,
        供生成器和后续 2.6 的断链机制使用。
        """
        X = self.x_nodes
        key = (self.comm.tobytes(), strict)
        cached = self.__dict__.get("_dist_cached_key")
        if cached == key:
            return X, self.__dict__["_dist_cached_M"]

        u = np.array([self.unit_of[n] for n in X])
        cm = self.comm_mask()
        same = u[:, None] == u[None, :]
        share = (cm @ cm.T) > 0
        has_c = cm.any(axis=1)
        M = np.full((len(X), len(X)), 3.0)
        M[share] = 2.0
        M[same] = 1.0
        np.fill_diagonal(M, 0.0)
        if strict:
            reachable = same | share | (has_c[:, None] & has_c[None, :])
            M[~reachable] = np.inf
        self.__dict__["_dist_cached_key"] = key
        self.__dict__["_dist_cached_M"] = M
        return X, M

    def comm_dist(self, x: str, y: str, strict: bool = False) -> int | float:
        _, M = self._dist_full(strict)
        return float(M[self.x_nodes.index(x), self.x_nodes.index(y)])

    def _slice(self, rows: list[str], cols: list[str], strict: bool = False) -> np.ndarray:
        X, M = self._dist_full(strict)
        pos = {n: i for i, n in enumerate(X)}
        return M[np.fromiter((pos[n] for n in rows), int, len(rows))][:,
                np.fromiter((pos[n] for n in cols), int, len(cols))]

    def dist_matrix_rd(self, max_d: int = 3) -> np.ndarray:
        """(nR, nD) 布尔掩码: 侦察节点与决策指控节点是否可通信(距离 <= max_d)。

        默认 3 = 本文主口径"可通信即成环"。依据: 原文式(3-5) 明确 d 取 {1,2,3}
        并把 d 当闭环时间的系数, 表 4-16 案例1 有 14/30 格是 d=3 —— 作者的求解
        可行域是全连通。唯一仍按 d<=2 ("直接通信") 算的量是 VI(R), 见
        metrics.node_importance 的 vi_max_d。
        """
        return self._slice(self.R, self.D) <= max_d

    def dist_matrix_da(self, max_d: int = 3) -> np.ndarray:
        """(nD, nA)"""
        return self._slice(self.D, self.A) <= max_d

    def dist_table(self, rows: list[str], cols: list[str]) -> np.ndarray:
        return self._slice(rows, cols)

    def ring_count_per_target(self, rd_max_d: int = 3,
                              da_max_d: int | None = None) -> np.ndarray:
        """每个目标形成的基本环数。用于可行性判断, 算法与 ooda_matrix 一致。"""
        R = self.recon_mask().astype(np.int64)        # (R, T)
        S = self.strike_mask().astype(np.int64)       # (A, T)
        M = self.cmd_mask().astype(np.int64)          # (D, A)
        if da_max_d is not None:
            M = M * self.dist_matrix_da(da_max_d).astype(np.int64)
        RD = self.dist_matrix_rd(rd_max_d).astype(np.int64)   # (R, D)
        Q = R.T @ (RD @ M)                            # (T, A)
        return (Q * S.T).sum(axis=1)

    # ---- 结构自检 ----
    def validate(self) -> list[str]:
        """返回违反论文建模约束的说明列表, 空列表表示全部通过。"""
        problems: list[str] = []
        nR, nD, nA, nT = len(self.R), len(self.D), len(self.A), len(self.T)

        # 公式 (2-27): 每个节点恰属一条层间超边, 每条超边最多 4 个节点
        seen: dict[str, int] = {}
        for u in self.units:
            if len(u.nodes) > 4:
                problems.append(f"作战单元 {u.uid} 抽象出 {len(u.nodes)} 个节点, 超过上限 4")
            for nid in u.nodes.values():
                if nid in seen:
                    problems.append(f"节点 {nid} 同时属于单元 {seen[nid]} 和 {u.uid}")
                seen[nid] = u.uid
        for pool in (self.R, self.D, self.A, self.C):
            for nid in pool:
                if nid not in seen:
                    problems.append(f"节点 {nid} 未挂到任何层间超边")

        # 公式 (2-19): 每个武器打击节点至少受一个决策指控节点指挥
        for j in range(nA):
            if not np.any(self.cmd[j, :] > 0):
                problems.append(f"打击节点 {self.A[j]} 不受任何决策指控节点指挥")

        # 公式 (2-23): 每个敌方目标至少被一个打击节点覆盖
        for i in range(nT):
            if not np.any(self.strike[i, :] > 0):
                problems.append(f"目标 {self.T[i]} 无打击节点覆盖")

        # 每个目标至少要能被侦察到, 否则不可能形成 OODA 环
        for i in range(nT):
            if not np.any(self.recon[i, :] > 0):
                problems.append(f"目标 {self.T[i]} 无侦察节点覆盖")

        # 联合可行性: 上面三条分别成立不代表存在一条完整环。
        # 实测原实现漏了这条时, 15 架规模下 300 个目标里有 2 个零环却自检通过。
        for name, cnt in zip(self.T, self.ring_count_per_target()):
            if cnt == 0:
                problems.append(f"目标 {name} 无任何可行 OODA 环 (无法杀伤)")

        # 能力值域 [0,1]
        for nid, v in self.caps.items():
            if not 0.0 <= v <= 1.0:
                problems.append(f"节点 {nid} 能力值 {v} 超出 [0,1]")

        if self.recon.shape != (nT, nR):
            problems.append("recon 形状错误")
        return problems

    def summary(self) -> str:
        return (
            f"我方节点 {len(self.R)}R + {len(self.D)}D + {len(self.A)}A + {len(self.C)}C "
            f"= {len(self.R) + len(self.D) + len(self.A) + len(self.C)}, "
            f"作战单元 {len(self.units)}, 敌方目标 {len(self.T)}"
        )
