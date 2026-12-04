"""杀伤链方案的混合变量编码 (M/N/S)、解码与可行性约束 (论文 3.1.3 / 3.2.3)。

任务编号按图 3-5: 目标 i 的三类任务编号为 3i+1 侦察、3i+2 决策、3i+3 打击。
向量 N 按任务分段, 段长 = 该任务的可分配节点数, 所以拓扑有效性由编码本身保证
(原文 3.2.3 末段: 这种编码"在满足拓扑约束的同时降低了向量维度")。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import itertools
from typing import Iterable, Sequence

import numpy as np

from .model import LayeredNetwork

R_TASK, D_TASK, A_TASK = 0, 1, 2
TASK_KINDS = (R_TASK, D_TASK, A_TASK)
KIND_LABEL = {R_TASK: "侦察感知", D_TASK: "判断决策", A_TASK: "武器打击"}


@dataclass(frozen=True)
class Task:
    target: int          # 目标下标, 0 起
    kind: int            # R_TASK / D_TASK / A_TASK

    @property
    def tid(self) -> int:
        return self.target * 3 + self.kind + 1


def tasks_of(m: int) -> tuple[Task, ...]:
    return tuple(Task(i, k) for i in range(m) for k in TASK_KINDS)


@dataclass
class Problem:
    """一个杀伤链生成实例。

    ring_legs 用第 2 章的成环判据 (主口径 d<=3) 决定 (R,D,A,T) 是否构成合法环,
    这样第 3 章的可行方案天然就是第 2 章数出来的环的子集 —— 两章共用一套判据。
    """
    net: LayeredNetwork
    demands: dict[str, dict[str, float]]
    pos_target: np.ndarray
    pos_node: dict[str, np.ndarray]
    max_RT: float
    max_DT: float
    max_AF: float
    rd_max_d: int = 3
    # 第 2 章主口径对 D-A 段"不额外要求通信"(原文 2.3.2 步骤(5) 用的是指控关系), 这里取 <=3。
    # 实测 n=8/15/40/100 四份网络下 "<=3" 与"不要求"的总环数完全相同, 两种写法在本文数据上等价。
    da_max_d: int = 3
    require_ring: bool = True
    # 4.3 案例专用: 原文表 4-16/4-17 直接公布了 d 矩阵 (权威值), 注入后 tables()
    # 不再从通信超边推导。None = 走第 2 章的推导口径 (现有全部案例不受影响)。
    d_override: tuple | None = None
    # 原文式 (3-3)/(3-4) 的 f1 只累加"同一节点相邻两个任务之间的目标间距", 不含
    # 驻地飞到第一个目标那一程 —— 于是"每个节点只飞一个目标"的方案 f1 恒为 0, 而
    # standoff (有人机后撤距离) 对 f1 完全没有影响。打开本开关补上入场航程 (只对
    # 侦察与打击节点计, 决策节点在后方的代价已经通过 f2 的 d*DT 计入)。
    # 默认关 = 保持原文口径, 现有前沿点/超体积/报告/图全部不变。
    f1_inbound: bool = False
    # 创新点接入 (本文追加, 原文没有这一项): 决策节点的认知疲劳放大 DT。
    # None = 原文口径, 现有前沿点/超体积/报告/图逐位不变;
    # {"decay": 0.9, "max_load": 8} = 同一决策节点每多承担一个决策任务, 能力按 decay
    # 衰减一档 (DT 同比放大), 承担数超过 max_load 后不再继续累加。
    # 只进目标函数 f2, 不动约束 (3-8) 的单任务 DT 上限 —— 否则可行域随负载变化,
    # 映射阶段的合法池要跟着重算, 与原文"先判约束再映射"的次序就对不上了。
    fatigue: dict | None = None
    # 创新点第二条接入 (原文只有 f1/f2 双目标): 第三个目标 f3 = 有人机暴露风险 + 认知负荷。
    # None = 双目标, 现有前沿/HV/产物逐位不变; 打开时 evaluate_n() 给三元组,
    # 超体积换成三维、Archive 的密度网格自动按维数走 (见 objectives.hypervolume_nd)。
    # {"decay": 0.9, "w_risk": 0.5, "w_load": 0.5} —— 两个分量都归一化到 [0,1],
    # 合成分数写成百分制, 不用指数惩罚 (那样 f3 会压过 f2, 前沿只剩一个目标在动)。
    f3: dict | None = None
    _cand: dict[int, tuple[str, ...]] = field(default_factory=dict)

    # ---- 构造 --------------------------------------------------------------
    @classmethod
    def from_network(cls, net: LayeredNetwork, *, max_RT: float = 30.0,
                     max_DT: float = 30.0, max_AF: float = 30.0,
                     pos_target=None, pos_node=None, demands=None,
                     require_ring: bool = True,
                     f1_inbound: bool = False,
                     fatigue: dict | None = None,
                     f3: dict | None = None) -> "Problem":
        pt = np.asarray(net.pos_target if pos_target is None else pos_target, dtype=float)
        if pos_node is not None:
            pn = {k: np.asarray(v, dtype=float) for k, v in pos_node.items()}
        else:
            order = list(net.node_order)
            po = np.asarray(net.pos_own, dtype=float)
            pn = {n: po[i] for i, n in enumerate(order)}
        dm = dict(net.task_demands if demands is None else demands)
        return cls(net=net, demands=dm, pos_target=pt, pos_node=pn,
                   max_RT=max_RT, max_DT=max_DT, max_AF=max_AF,
                   require_ring=require_ring, f1_inbound=f1_inbound, fatigue=fatigue,
                   f3=f3)

    @property
    def targets(self) -> tuple[str, ...]:
        return tuple(self.net.T)

    @property
    def tasks(self) -> tuple[Task, ...]:
        return tasks_of(len(self.net.T))

    def demand(self, t: Task) -> float:
        """该任务的资源需求量 (侦察时间 / 信息处理量 / 火力资源)。"""
        key = {R_TASK: "RT", D_TASK: "IC", A_TASK: "AF"}[t.kind]
        return float(self.demands[self.net.T[t.target]][key])

    def cap(self, kind: int) -> float:
        return {R_TASK: self.max_RT, D_TASK: self.max_DT, A_TASK: self.max_AF}[kind]

    def manned_node(self, node: str) -> bool:
        """该节点所属作战单元是否有人。第 2 章的超边把"同一架飞机"绑在一起,
        所以有人/无人是单元属性, 不是节点属性 (决策节点在有人机上, 它拆出的 A 也才有人)。"""
        uid = self.net.unit_of.get(node)
        return bool(self.net.manned.get(uid, False)) if uid is not None else False

    def candidates(self, t: Task) -> tuple[str, ...]:
        """该任务在拓扑上可分配的节点集合 R(T_i) / D / A(T_i)。"""
        if t.tid in self._cand:
            return self._cand[t.tid]
        net = self.net
        i = t.target
        if t.kind == R_TASK:
            out = tuple(net.R[j] for j in np.flatnonzero(net.recon[i] > 0))
        elif t.kind == D_TASK:
            out = tuple(net.D)                      # 假设(6): 任意决策节点可做任意目标
        else:
            out = tuple(net.A[j] for j in np.flatnonzero(net.strike[i] > 0))
        self._cand[t.tid] = out
        return out

    def candidate_sets(self) -> dict:
        """candidates() 的 frozenset 版, 一次算好长期复用。

        为什么要有这一条: `violations()` 每判一个方案就要给每个任务现构造一次集合,
        实测占可行性判定的 40% (200 架那一档 136/377 微秒), 而候选集只由拓扑决定、
        全程不变。成员判断的结果与 `set(candidates(t))` 完全一致 ⟹ **等价改动**
        (不动浮点、不动随机数、不动搜索轨迹)。
        """
        cached = self.__dict__.get("_candset_cache")
        if cached is None:
            cached = {t.tid: frozenset(self.candidates(t)) for t in self.tasks}
            self.__dict__["_candset_cache"] = cached
        return cached

    # ---- 环合法性 ----------------------------------------------------------
    def tables(self):
        """缓存 R/D/A 的名称下标与两张通信链路长度矩阵, 供 ring_ok、f2 与算法映射查表。

        原来每次判据都调 net.comm_dist(), 它内部用 x_nodes.index() 做线性查找;
        编队到 200 架以上时这一项就成了主要开销。语义完全不变, 只是换成矩阵查表。
        """
        t = self.__dict__.get("_tables_cache")
        if t is None:
            net = self.net
            if self.d_override is not None:
                d_rd, d_da = (np.asarray(v, dtype=float) for v in self.d_override)
            else:
                d_rd = np.asarray(net.dist_table(net.R, net.D), dtype=float)
                d_da = np.asarray(net.dist_table(net.D, net.A), dtype=float)
            t = ({n: i for i, n in enumerate(net.R)},
                 {n: i for i, n in enumerate(net.D)},
                 {n: i for i, n in enumerate(net.A)},
                 d_rd, d_da)
            self.__dict__["_tables_cache"] = t
        return t

    def static_distances(self):
        """目标两两之间、以及驻地到目标的静态欧氏距离表 (供 f1 查表)。

        表用 objectives._dist 逐项构造, 与旧版"每次评估现算距离"逐位相同;
        用 list 而不是 ndarray 是为了让累加全程停留在 Python float 上。
        """
        cached = self.__dict__.get("_sdist_cache")
        if cached is None:
            from .objectives import _dist
            pt = self.pos_target
            tt = [[_dist(pt[a], pt[b]) for b in range(len(pt))] for a in range(len(pt))]
            nt = ({n: [_dist(p, pt[b]) for b in range(len(pt))] for n, p in self.pos_node.items()}
                  if self.f1_inbound else {})
            cached = (tt, nt)
            self.__dict__["_sdist_cache"] = cached
        return cached

    def closure_tables(self):
        """f2 的静态查表: 逐目标 RT 需求、逐 (目标, 决策节点) 的 DT = IC/Ability。

        与 static_distances 同一个配方: 表达式与 demand()/decision_time() 逐项一致,
        只是算一次; 表项是 Python float, 与原来两个函数的返回类型相同, 浮点结果逐位不变。
        """
        cached = self.__dict__.get("_closure_cache")
        if cached is None:
            rt = [float(self.demands[t]["RT"]) for t in self.net.T]
            dt = [[float(self.demands[t]["IC"]) / float(self.net.caps[d])
                   for d in self.net.D] for t in self.net.T]
            cached = (rt, dt)
            self.__dict__["_closure_cache"] = cached
        return cached

    def fatigue_loads(self, plan: "Plan") -> list[int] | None:
        """各决策节点在该方案里承担了几个决策任务; 没开疲劳时返回 None (调用侧走原路径)。

        原文假设 (6): 决策任务只能由单个节点独立完成, 所以每个决策任务恰好贡献 1 次负载。
        """
        if self.fatigue is None:
            return None
        dp = self.tables()[1]
        loads = [0] * len(self.net.D)
        for i in range(len(self.net.T)):
            d = plan.nodes[i * 3 + D_TASK]
            if d:
                loads[dp[d[0]]] += 1
        return loads

    def fatigue_factor(self, j: int, k: int) -> float:
        """DT 放大倍数。

        两种给法: {"mult": [1.0, m1, m2, ...]} = 直接给标定好的倍数表 (本文实验用这一种,
        倍数由 equipment.fatigue_curve 走 AdAHP 链条算出); {"decay": 0.9} = 用 decay^-k。
        列成表是为了不在每次评估里现算 pow。
        """
        cfg = tuple(sorted((self.fatigue or {}).items(), key=lambda kv: str(kv[0])))
        cached = self.__dict__.get("_fatigue_cache")
        if cached is None or cached[0] != cfg:
            f = dict(self.fatigue or {})
            mx = int(f.get("max_load", 8))
            if "mult" in f:
                base = [float(v) for v in f["mult"]]
                tab = base[:mx + 1] + [base[min(mx, len(base) - 1)]] * (256 - min(mx + 1, 256))
            else:
                dec = float(f.get("decay", 0.9))
                tab = [dec ** (-min(k, mx)) for k in range(256)]
            cached = self.__dict__["_fatigue_cache"] = (cfg, tab)
        return cached[1][min(k, 255)]

    def ring_ok(self, target: int, r: str, d: str, a: str) -> bool:
        net = self.net
        rp, dp, ap, d_rd, d_da = self.tables()
        i_r, i_d, i_a = rp[r], dp[d], ap[a]
        return bool(
            net.recon[target, i_r] > 0
            and net.cmd[i_a, i_d] > 0
            and net.strike[target, i_a] > 0
            and d_rd[i_r, i_d] <= self.rd_max_d
            and d_da[i_d, i_a] <= self.da_max_d
        )

    def decision_time(self, d: str, target: int) -> float:
        """式 (3-1) DT = IC / Ability。原文 Ability_I 指信息处理能力,
        本文只有第 2 章量化出的决策指控综合能力值, 用它代替并记录该偏差。"""
        ic = float(self.demands[self.net.T[target]]["IC"])
        return ic / float(self.net.caps[d])


# --------------------------------------------------------------------------
# 方案: M 顺序 + 每任务选中的节点 + 每任务各节点消耗的资源
# --------------------------------------------------------------------------
@dataclass
class Plan:
    M: tuple[int, ...]
    nodes: tuple[tuple[str, ...], ...]     # 与 prob.tasks 同序, 每个任务选中的节点
    res: tuple[tuple[float, ...], ...]     # 与 nodes 同形状, 未被选中的位置不会出现

    def task_nodes(self, idx: int) -> tuple[str, ...]:
        return self.nodes[idx]


def split_resources(need: float, cap: float, n: int) -> tuple[float, ...] | None:
    """把任务需求拆到 n 个协同节点上: 逐个灌到上限, 最后一个装余量。

    唯一的一份实现 —— 初始化与枚举都走这里, 否则同一个方案在两条路径上会拿到
    不同的 S, 而 f1/f2 与 S 无关这件事只在"满足需求"成立时才不影响结论。
    """
    if n <= 0 or need > cap * n + 1e-9:
        return None
    out, left = [], need
    for _ in range(n):
        give = min(cap, left)
        out.append(round(give, 6))
        left -= give
    return tuple(out)


def _segment_layout(prob: Problem) -> tuple[tuple[int, int], ...]:
    """每个任务在 N/S 向量中的 (起点, 长度)。"""
    out, off = [], 0
    for t in prob.tasks:
        n = len(prob.candidates(t))
        out.append((off, n))
        off += n
    return tuple(out)


def to_vectors(prob: Problem, plan: Plan) -> tuple[tuple[int, ...], tuple[float, ...]]:
    """把方案摊平成原文的 N (二值) 与 S (连续) 向量, 供 PSO 使用。"""
    layout = _segment_layout(prob)
    N: list[int] = [0] * sum(n for _, n in layout)
    S: list[float] = [0.0] * len(N)
    for k, (off, n) in enumerate(layout):
        cands = prob.candidates(prob.tasks[k])
        chosen = dict(zip(plan.nodes[k], plan.res[k]))
        for j, c in enumerate(cands):
            if c in chosen:
                N[off + j] = 1
                S[off + j] = chosen[c]
    return tuple(N), tuple(S)


def from_vectors(prob: Problem, M: Sequence[int], N: Sequence[int],
                 S: Sequence[float]) -> Plan:
    layout = _segment_layout(prob)
    nodes, res = [], []
    for k, (off, n) in enumerate(layout):
        picked = [(prob.candidates(prob.tasks[k])[j], S[off + j])
                  for j in range(n) if N[off + j]]
        nodes.append(tuple(p for p, _ in picked))
        res.append(tuple(s for _, s in picked))
    return Plan(tuple(M), tuple(nodes), tuple(res))


# --------------------------------------------------------------------------
# 约束 (3-7) 全覆盖 / (3-8) 资源满足 / (3-9) 单任务上限 / (3-10) 时序 + 拓扑
# --------------------------------------------------------------------------
def task_static_violations(prob: Problem, plan: Plan, k: int) -> list[str]:
    """单个任务的非时序检查: 式 (3-7)(3-8)(3-9) + 假设(6) + 决策 DT 越限。

    从 violations() 里拆出来是为了能做增量判定 (局部搜索每试一个移动只改一个任务的分组)。
    **判据内容一字未动**, 包括原来那句 `if not chosen: ... continue` —— 未分配的任务
    后面的检查全部跳过, 这条必须保住, 否则空分组会额外报出一条"资源不满足最小需求"。
    """
    bad: list[str] = []
    t = prob.tasks[k]
    chosen, alloc = plan.nodes[k], plan.res[k]
    cands = prob.candidate_sets()[t.tid]
    if not chosen:                                   # (3-7)
        bad.append(f"T{t.target+1}{KIND_LABEL[t.kind][:2]} 未分配任何节点")
        return bad
    if not set(chosen) <= cands:
        bad.append(f"T{t.target+1}{KIND_LABEL[t.kind][:2]} 分配了拓扑上不具备关系的节点")
    if any(s > prob.cap(t.kind) + 1e-9 for s in alloc):   # (3-9)
        bad.append(f"T{t.target+1}{KIND_LABEL[t.kind][:2]} 单节点资源超过上限")
    if sum(alloc) + 1e-9 < prob.demand(t):                # (3-8)
        bad.append(f"T{t.target+1}{KIND_LABEL[t.kind][:2]} 资源不满足最小需求")
    if t.kind == D_TASK and len(chosen) > 1:               # 假设(6)
        bad.append(f"T{t.target+1} 判断决策任务不允许协同")
    if t.kind == D_TASK:
        # 决策任务的"最小需求"取式 (3-1) 的 DT = IC / Ability, 不是 IC 本身:
        # 式 (3-16) 给决策节点分配的资源上界是 DT_max, 与之同量纲的是 DT。
        # 原文没有交代 IC 与 DT_max 的换算 (一个是信息处理量、一个是时间), 这里
        # 按"同量纲才可比"取 DT, 并记录该偏差。枚举器与初始化用的是同一条判据。
        for d in chosen:
            dt = prob.decision_time(d, t.target)
            if dt > prob.cap(D_TASK) + 1e-9:
                bad.append(f"T{t.target+1} 判断决策: DT={dt:.1f} 越过单节点上限 "
                           f"{prob.cap(D_TASK):.1f} (节点 {d} 能力不足)")
    return bad


def task_order_violations(prob: Problem, plan: Plan, k: int, pos: dict) -> list[str]:
    """单个任务的时序检查 (式 3-10)。未分配节点的任务在原判据里被 continue 跳过, 这里同样跳过。"""
    t = prob.tasks[k]
    if not plan.nodes[k] or t.kind == R_TASK:
        return []
    pre = Task(t.target, t.kind - 1)
    if pos[pre.tid] > pos[t.tid]:
        return [f"T{t.target+1} 违反 OODA 时序: {KIND_LABEL[t.kind]} 早于前序任务"]
    return []


def target_ring_violations(prob: Problem, plan: Plan, target: int) -> list[str]:
    """单个目标的环合法性 —— 本文定稿口径, 原文 3.1.3 的约束里**没有**这一条。

    原文 3.1.3 只要求节点与目标间具备相应连边。本文定稿 (2026-11-01): 链必须是第 2 章
    数出来的合法环, 两章共用一套判据; 协同方案要求被用节点的全笛卡尔积都成环 —— 决策任务
    单节点 (假设 6), 所以侦察小组与打击小组里的每一个成员都必须与该决策节点构成合法环,
    否则该成员在这一环里根本执行不了。放开这条只会得到"看着能行、打不出来"的方案。
    require_ring=False 仅保留作对照 (run_chain 的案例 E、4.3 用原文约束), 不是可选口径。
    """
    if not prob.require_ring:
        return []
    bad: list[str] = []
    rs = plan.nodes[target * 3]
    as_ = plan.nodes[target * 3 + 2]
    for d in plan.nodes[target * 3 + D_TASK]:
        for r in rs:
            for a in as_:
                if not prob.ring_ok(target, r, d, a):
                    bad.append(f"T{target+1} 的 ({r},{d},{a}) 不构成合法 OODA 环")
    return bad


def violations(prob: Problem, plan: Plan) -> list[str]:
    """整条可行性判定 —— 就是下面三块的拼装, **没有第二份实现**。

    消息顺序与拆分之下一字相同: 先按任务序号逐个 (静态段 + 时序段), 再按目标序号逐个环段。
    """
    tasks = prob.tasks
    if sorted(plan.M) != [t.tid for t in tasks]:
        return ["M 不是任务编号的一个排列"]
    pos = {tid: k for k, tid in enumerate(plan.M)}
    bad: list[str] = []
    for k in range(len(tasks)):
        bad += task_static_violations(prob, plan, k)
        bad += task_order_violations(prob, plan, k, pos)
    if prob.require_ring:
        for i in range(len(prob.net.T)):
            bad += target_ring_violations(prob, plan, i)
    return bad


class Feasibility:
    """violations() 的增量版: 一次移动只改一个任务的分组 (或只改 M 的顺序), 就只重判那几格。

    为什么必须有: 局部搜索每试一个移动都要整条判一遍, 200 架那一档实测 377 微秒/次、
    每个解要试 2.7 万次 —— 占掉局部搜索时间的大头, 而且随任务数继续涨。

    与整条 violations() 的**布尔结果必须一致** (消息列表不要求一致, 只需要"有没有违规"同值)。
    验收在 `_equiv_candset.py`: 逐点对拍 + 端到端逐位相同, 另外本类在 joint_search 里
    每 512 个移动会拿整条 violations() 复核自己一次 (成本 0.2%), 不一致就当场 AssertionError。
    """

    __slots__ = ("prob", "tids", "static", "order", "ring", "n_static", "n_order",
                 "n_ring", "pos", "m_ok")

    def __init__(self, prob: Problem, plan: Plan):
        self.prob = prob
        self.tids = [t.tid for t in prob.tasks]
        self.static = [False] * len(prob.tasks)
        self.order = [False] * len(prob.tasks)
        self.ring = [False] * len(prob.net.T)
        self.m_ok = True
        self.pos = {}
        self.n_static = self.n_order = self.n_ring = 0
        self.reset(plan)

    def reset(self, plan: Plan) -> None:
        """全量重算一遍缓存 (只在局部搜索开头做一次, 之后走增量)。"""
        p = self.prob
        self.m_ok = sorted(plan.M) == self.tids
        self.n_static = self.n_order = self.n_ring = 0
        if not self.m_ok:
            self.pos = {}
            return
        self.pos = {tid: k for k, tid in enumerate(plan.M)}
        for k in range(len(p.tasks)):
            self.static[k] = bool(task_static_violations(p, plan, k))
            self.order[k] = bool(task_order_violations(p, plan, k, self.pos))
        self.n_static = sum(self.static)
        self.n_order = sum(self.order)
        if p.require_ring:
            for i in range(len(p.net.T)):
                self.ring[i] = bool(target_ring_violations(p, plan, i))
            self.n_ring = sum(self.ring)

    def ok_group(self, plan: Plan, k: int) -> bool:
        """只有任务 k 的分组/资源变了 (M 不动): 重判任务 k 那一格 + 它所属目标的环那一格。"""
        if not self.m_ok:
            return False
        p = self.prob
        t = p.tasks[k]
        if task_static_violations(p, plan, k):
            return False
        if self.n_static - (1 if self.static[k] else 0) > 0:
            return False
        if self.n_order > 0:
            return False
        if p.require_ring:
            if target_ring_violations(p, plan, t.target):
                return False
            if self.n_ring - (1 if self.ring[t.target] else 0) > 0:
                return False
        return True

    def commit_group(self, plan: Plan, k: int) -> None:
        """接受了这个移动, 把缓存里对应的格子更新掉。"""
        p = self.prob
        self.static[k] = bool(task_static_violations(p, plan, k))
        self.n_static = sum(self.static)
        if p.require_ring:
            i = p.tasks[k].target
            self.ring[i] = bool(target_ring_violations(p, plan, i))
            self.n_ring = sum(self.ring)

    def ok_order(self, plan: Plan) -> bool:
        """只有 M 的顺序变了 (分组不动): 静态那两截全部复用, 只重算时序。"""
        if not self.m_ok or sorted(plan.M) != self.tids:
            return False
        pos = {tid: k for k, tid in enumerate(plan.M)}
        for k in range(len(self.prob.tasks)):
            if task_order_violations(self.prob, plan, k, pos):
                return False
        return self.n_static == 0 and self.n_ring == 0

    def commit_order(self, plan: Plan) -> None:
        self.pos = {tid: k for k, tid in enumerate(plan.M)}
        for k in range(len(self.prob.tasks)):
            self.order[k] = bool(task_order_violations(self.prob, plan, k, self.pos))
        self.n_order = sum(self.order)


def is_feasible(prob: Problem, plan: Plan) -> bool:
    return not violations(prob, plan)


# --------------------------------------------------------------------------
# 构造工具
# --------------------------------------------------------------------------
def linear_extensions(m: int) -> Iterable[tuple[int, ...]]:
    """所有满足"同目标内 侦察<决策<打击"的任务编号排列 (图 3-6 的穷举版)。"""
    nxt = [0] * m                     # 每个目标已放出的任务数
    seq: list[int] = []

    def rec():
        if len(seq) == 3 * m:
            yield tuple(seq)
            return
        for i in range(m):
            if nxt[i] < 3:
                tid = i * 3 + nxt[i] + 1
                nxt[i] += 1
                seq.append(tid)
                yield from rec()
                seq.pop()
                nxt[i] -= 1

    yield from rec()


def init_M(m: int, rng: np.random.Generator) -> tuple[int, ...]:
    """图 3-6 的随机初始化: 每次从"各目标当前队首"里随机挑一个。"""
    nxt = [0] * m
    out: list[int] = []
    while len(out) < 3 * m:
        head = [i for i in range(m) if nxt[i] < 3]
        i = int(rng.choice(head))
        out.append(i * 3 + nxt[i] + 1)
        nxt[i] += 1
    return tuple(out)


def init_plan(prob: Problem, rng: np.random.Generator, *,
              cooperative: bool = False, grid: float = 1.0) -> Plan:
    """按 3.2.3 初始化一个可行个体: 先 M, 再逐任务选节点并分配资源, 不满足就重选。"""
    for _ in range(400):
        M = init_M(len(prob.net.T), rng)
        nodes, res = [], []
        ok = True
        for t in prob.tasks:
            cands = list(prob.candidates(t))
            if not cands:
                ok = False
                break
            picked = _pick_resources(prob, t, cands, rng, cooperative, grid)
            if picked is None:
                ok = False
                break
            nodes.append(tuple(p for p, _ in picked))
            res.append(tuple(s for _, s in picked))
        if ok:
            plan = Plan(M, tuple(nodes), tuple(res))
            if not violations(prob, plan):
                return plan
    raise RuntimeError("初始化 400 次仍得不到可行个体, 请检查网络是否本身无解")


def _pick_resources(prob: Problem, t: Task, cands: list[str],
                    rng: np.random.Generator, cooperative: bool, grid: float):
    """单任务内的节点选择 + 资源分配; 返回 None 表示此任务在当前拓扑下无解。"""
    need = prob.demand(t)
    cap = prob.cap(t.kind)
    if t.kind == D_TASK:                       # 决策任务必须单节点, 且 DT 受上限约束
        legal = [c for c in cands if prob.decision_time(c, t.target) <= cap + 1e-9]
        if not legal:
            return None
        d = legal[int(rng.integers(len(legal)))]
        return [(d, prob.decision_time(d, t.target))]

    if not cands:
        return None
    if need <= cap + 1e-9:
        n = int(rng.integers(len(cands)))
        return [(cands[n], need)]
    if not cooperative:
        return None
    size = int(np.ceil(need / cap))
    if size > len(cands):
        return None
    chosen = list(rng.choice(len(cands), size=size, replace=False))
    alloc = split_resources(need, cap, size)
    if alloc is None:
        return None
    return [(cands[i], s) for i, s in zip(chosen, alloc)]
