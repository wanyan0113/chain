"""编队输入自动生成器 (论文 4.2.1 节随机网络构造规则的参数化推广)。

论文 4.2.1 本身就是"按规则生成节点能力与拓扑": 表 4-9 给出能力值区间与四个连通概率,
按规则 1 / 规则 2 各生成 50 组网络做对比。本模块把那段一次性的人工构造改造成
规模可配、随机种子可复现的生成器。

生成流程:
  1. 按表 4-1 的机型经验分布外推出 n 架飞机的机型构成
  2. 每架飞机按机型抽象出 R/D/A/C 节点 (层间超边), 有人/无人属性记在单元上
  3. 节点能力值按区间采样 (与表 4-9 同法); 也可切到 AdAHP 底层指标模式
  4. 生成侦察/指控/打击/通信四类层内关系, 并强制满足式(2-19)(2-23) 的覆盖约束
  5. 给出敌我坐标与各目标三类任务的资源需求, 供第 3 章杀伤链生成直接使用

默认参数选择理由见 FormationConfig 的字段注释。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from . import equipment as EQ
from .model import CombatUnit, LayeredNetwork

# ---------------------------------------------------------------------------
# 机型模板: 按论文表 4-1 的 15 架构成取经验频率
#   预警机1 侦察机1 中继无人机2 战斗机3 无人侦察机3 察打一体无人机2 巡航导弹3 (=15)
# layers 表示该机型可抽象出的节点层; 只有 manned 机型默认具备 D 能力,
# 与论文 4.1.2 "有人机更多担任决策指控中心"的作战规则一致。
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AircraftType:
    name: str
    share: float          # 在编队中的占比
    manned: bool
    layers: tuple[str, ...]
    cap_range: tuple[float, float]   # 能力值采样区间
    can_gain_command: bool = False   # 是否允许被赋予有限自主决策能力


DEFAULT_FLEET: tuple[AircraftType, ...] = (
    AircraftType("预警机", 1 / 15, True, ("R", "D", "C"), (0.75, 0.90)),
    AircraftType("侦察机", 1 / 15, True, ("R",), (0.20, 0.40)),
    AircraftType("中继无人机", 2 / 15, False, ("C",), (0.45, 0.70)),
    AircraftType("战斗机", 3 / 15, True, ("D", "A"), (0.55, 0.80)),
    AircraftType("无人侦察机", 3 / 15, False, ("R",), (0.35, 0.55), True),
    AircraftType("察打一体无人机", 2 / 15, False, ("R", "A"), (0.25, 0.45), True),
    AircraftType("巡航导弹", 3 / 15, False, ("A",), (0.55, 0.85)),
)


@dataclass
class FormationConfig:
    n_units: int = 15
    seed: int = 20230101
    n_targets: int | None = None      # None => 按 sqrt 规律自动推导
    area_size: float = 200.0

    # 连通概率, 对齐表 4-9。默认取规则 2 一档的量级:
    # 规则 1 的 0.9/0.9/0.8 在 20 节点时平均 744 环, 放大到 500 架会到 1e8 量级,
    # 指标数值失去可读性; 这里默认用规则 2 的稀疏度, 需要时再调高。
    p_recon: float = 0.50
    p_command: float = 0.60
    p_strike: float = 0.60
    p_comm: float = 0.40

    # 无人机是否允许具备有限决策指控能力 (0 = 只有有人机能出 D 节点)。
    # 打开该项可为"有人机疲劳轮换"提供调度空间, 见论文 2.6 创新点的风险分析。
    uav_command_ratio: float = 0.0

    # 目标三类任务的资源需求区间, 取自论文表 4-11 ~ 4-15 的观测范围
    rt_range: tuple[float, float] = (60, 120)
    ic_range: tuple[float, float] = (20, 60)
    af_range: tuple[float, float] = (50, 110)
    # 布阵偏置: 0 = 纯随机均匀(与论文一致); >0 时有人机整体后撤、无人机前出,
    # 对应论文 4.1.2 "侦察与打击任务优先由无人装备完成, 有人机担任决策指控中心"。
    standoff: float = 0.0

    # 单节点资源消耗上限, 对齐论文 4.3.1 的 RT_max=150 / DT_max=80 / AF_max=120;
    # 任务需求刻意可以超过它, 用来逼出"单节点干不完、必须协同"的情形。
    rt_max: float = 150.0
    dt_max: float = 80.0
    af_max: float = 120.0

    # "capability" = 直接抽能力值 (与论文 4.2.1 表 4-9 同法, 阶段 C 用)
    # "equipment"  = 先抽装备原始参数再过 AdAHP (论文第 2 章完整链条, 创新点 2.6 必须用)
    param_mode: str = "capability"

    fleet: tuple[AircraftType, ...] = DEFAULT_FLEET
    # 指定各层的节点总数, 例如论文 4.2.1 两档规则都固定 {R:6, D:3, A:8, C:3}。
    # 给定后会反解机型计数, 使层节点数恰好命中; 解不出则回退到按占比抽样。
    layer_targets: dict[str, int] | None = None


def auto_targets(n_units: int) -> int:
    """目标数按亚线性放大, 锚定论文 15 架 : 10 目标。

    环数本质是 |R|x|D|x|A| 的三重乘积, 目标数只线性放大; 若同比放大到 333,
    平均环数会再乘约 6 倍, 指标失去可比性。取 m = round(10*sqrt(n/15))。
    """
    return max(10, int(round(10 * math.sqrt(n_units / 15.0))))


def solve_layer_targets(fleet: tuple[AircraftType, ...], layer_targets: dict[str, int],
                        n_units: int, max_iter: int = 40000) -> tuple[dict[str, int], int]:
    """返回 (机型计数, 残余偏差)。偏差为 0 表示层节点数精确命中。"""
    """反解机型计数, 使各层节点数恰好等于 layer_targets 且总架数为 n_units。

    论文 4.2.1 两档规则都把层节点数固定为 6R/3D/8A/3C, 只是飞机数不同
    (16 架对 11 架)。不固定层节点数的话, 两档的 R x D x A 组合容量不同,
    环数倍率里会混进结构差异而不是纯连通性差异, 与论文不可比。

    用最陡下降 + 机型互换求解; 小规模问题可在毫秒级收敛到精确解。
    """
    names = [t.name for t in fleet]
    sig = {t.name: t.layers for t in fleet}
    need = dict(layer_targets)

    def deviation(counts: dict[str, int]) -> int:
        d = abs(sum(counts.values()) - n_units) * 10
        for L, want in need.items():
            got = sum(c for n, c in counts.items() if L in sig[n])
            d += abs(got - want) * 3 if L in ("R", "D", "A", "C") else abs(got - want)
        return d

    counts = {n: 0 for n in names}
    counts[names[0]] = n_units
    cur = deviation(counts)
    rng = np.random.default_rng(0)
    for _ in range(max_iter):
        if cur == 0:
            return counts, 0
        best = None
        for t1 in names:
            if counts[t1] == 0:
                continue
            for t2 in names:
                if t2 == t1:
                    continue
                counts[t1] -= 1
                counts[t2] += 1
                nd = deviation(counts)
                if best is None or nd < best[0]:
                    best = (nd, t1, t2)
                counts[t1] += 1
                counts[t2] -= 1
        if best is None or best[0] >= cur:
            t1 = next((n for n in names if counts[n] > 0), None)
            if t1 is None:
                break
            counts[t1] -= 1
            counts[names[int(rng.integers(len(names)))]] += 1
            cur = deviation(counts)
            continue
        _, t1, t2 = best
        counts[t1] -= 1
        counts[t2] += 1
        cur = best[0]
    return counts, cur


def _allocate_types(n_units: int, fleet: tuple[AircraftType, ...]) -> list[AircraftType]:
    """按占比取整 + 最大余数法补齐, 保证总数恰好为 n_units。"""
    shares = np.array([t.share for t in fleet], dtype=float)
    shares = shares / shares.sum()
    exact = shares * n_units
    base = np.floor(exact).astype(int)
    remainder = n_units - int(base.sum())
    order = np.argsort(-(exact - base))
    for i in range(remainder):
        base[order[i % len(fleet)]] += 1
    out: list[AircraftType] = []
    for t, k in zip(fleet, base):
        out.extend([t] * int(k))
    return out


def generate(cfg: FormationConfig) -> LayeredNetwork:
    """按配置生成一个分层作战网络。返回的 LayeredNetwork 与手工案例结构完全同构。"""
    rng = np.random.default_rng(cfg.seed)
    m = cfg.n_targets if cfg.n_targets is not None else auto_targets(cfg.n_units)

    layer_dev = 0
    if cfg.layer_targets is not None:
        counts, layer_dev = solve_layer_targets(cfg.fleet, cfg.layer_targets, cfg.n_units)
        types = []
        for t in cfg.fleet:
            types.extend([t] * counts[t.name])
        if len(types) != cfg.n_units:
            types = _allocate_types(cfg.n_units, cfg.fleet)
    else:
        types = _allocate_types(cfg.n_units, cfg.fleet)
    units: list[CombatUnit] = []
    caps: dict[str, float] = {}
    counters = {"R": 0, "D": 0, "A": 0, "C": 0}
    layer_nodes: dict[str, list[str]] = {k: [] for k in counters}
    node_type: dict[str, str] = {}

    for idx, t in enumerate(types, start=1):
        nodes: dict[str, str] = {}
        layers = list(t.layers)
        # 只有带传感器的无人机才谈得上"有限自主决策"; 巡航导弹与中继机不参与。
        if (not t.manned and t.can_gain_command and cfg.uav_command_ratio > 0
                and rng.random() < cfg.uav_command_ratio):
            layers.append("D")
        for L in layers:
            counters[L] += 1
            nid = f"{L}{counters[L]}"
            nodes[L] = nid
            lo, hi = t.cap_range
            if cfg.param_mode != "equipment":
                caps[nid] = float(rng.uniform(lo, hi))
            layer_nodes[L].append(nid)
            node_type[nid] = t.name
        units.append(CombatUnit(uid=idx, label=f"{t.name}#{idx}", manned=t.manned, nodes=nodes))

    params: dict[str, np.ndarray] = {}
    if cfg.param_mode == "equipment":
        caps, params = _caps_from_equipment(rng, layer_nodes, node_type)

    targets = [f"T{i}" for i in range(1, m + 1)]
    R, D, A, C = (layer_nodes[k] for k in ("R", "D", "A", "C"))
    nR, nD, nA, nC, nT = len(R), len(D), len(A), len(C), len(targets)
    if nD == 0 or nC == 0:
        raise ValueError("编队规模过小, 未生成决策指控或通信链路节点")

    # recon (nT, nR) 边权取侦察节点能力; cmd (nA, nD) 取指控节点能力;
    # strike (nT, nA) 取打击节点能力 —— 朝向与论文图 4-4~4-6 一致。
    recon = _gen_bipartite(rng, caps, R, targets, cfg.p_recon)
    cmd = _gen_bipartite(rng, caps, D, A, cfg.p_command)
    strike = _gen_bipartite(rng, caps, A, targets, cfg.p_strike)
    _ensure_rows_covered(rng, recon, caps, R)      # 每个目标至少能被一个节点侦察到
    _ensure_rows_covered(rng, cmd, caps, D)        # 式(2-19) 每个打击节点至少受一个指控
    _ensure_rows_covered(rng, strike, caps, A)     # 式(2-23) 每个目标至少被一个火力覆盖

    comm = _gen_comm(rng, cfg, caps, units, R, D, A, C)

    # 三条单独的覆盖约束全满足, 仍可能存在"没有任何完整环"的目标:
    # 能看到它的侦察节点, 与能打到它的打击节点的指控上级, 两者之间不通。
    # 实测漏掉本步时 15 架规模下约 0.7% 的目标无解, 会让第 3 章的 f2=max(CT) 直接爆。

    net = LayeredNetwork(
        units=units, targets=targets, caps=caps,
        recon=recon, cmd=cmd, strike=strike, comm=comm,
    ).finalize()
    net.task_demands = _gen_task_demands(rng, cfg, m)
    net.pos_target = _gen_positions(rng, m, cfg.area_size)
    kinds = ["manned" if net.unit_of[n] in {u.uid for u in net.units if u.manned}
             else "uav" for n in (R + D + A + C)]
    net.pos_own = _gen_positions(rng, len(kinds), cfg.area_size,
                                 centroid=net.pos_target.mean(axis=0),
                                 kinds=kinds, standoff=cfg.standoff)
    net.node_order = R + D + A + C
    net.layer_target_deviation = layer_dev
    net.node_type = node_type
    net.params = params
    net.repair_count = _repair_infeasible_targets(rng, net)   # type: ignore[attr-defined]
    return net


def _caps_from_equipment(rng, layer_nodes: dict[str, list[str]],
                         node_type: dict[str, str]) -> tuple[dict[str, float], dict]:
    """AdAHP 详细模式: 装备原始参数 -> 固定基准归一化 -> AdAHP 权重加权 -> 能力值。

    同机型节点共享同一组偏向因子 (体现有人/无人的物理区别), 个体之间在
    基准区间内独立抖动, 因此同机型多架飞机的能力值不会完全相同。
    """
    from .quantify import weights_for

    caps: dict[str, float] = {}
    params: dict[str, np.ndarray] = {}
    for layer, nodes in layer_nodes.items():
        if not nodes:
            continue
        raw = np.zeros((len(nodes), len(EQ.INDICATORS[layer])))
        order = {n: i for i, n in enumerate(nodes)}
        by_type: dict[str, list[int]] = {}
        for n in nodes:
            by_type.setdefault(node_type[n], []).append(order[n])
        for tname, idxs in by_type.items():
            raw[idxs] = EQ.sample_params(rng, layer, tname, len(idxs))
        w, _ = weights_for(layer)
        vals = EQ.score(layer, raw, w)
        for n, v in zip(nodes, vals):
            caps[n] = float(v)
        params[layer] = raw
    return caps, params


def _gen_bipartite(rng, caps, cols, rows, p) -> np.ndarray:
    """生成 (len(rows), len(cols)) 的关系矩阵, 值取"列"侧节点的能力值。

    与论文一致: 侦察层边权取侦察节点能力, 指控层取指控节点能力, 打击层取打击节点能力。
    """
    M = np.zeros((len(rows), len(cols)))
    for j, col in enumerate(cols):
        hit = rng.random(len(rows)) < p
        M[hit, j] = caps[col]
    return M


def _ensure_rows_covered(rng, M, caps, cols) -> None:
    """保证每一行至少有一个非零。

    行的语义随层不同: 侦察/打击层的行是敌方目标 (式 2-23 要求每个目标被覆盖),
    指控层的行是打击节点 (式 2-19 要求每个打击节点至少受一个指控节点指挥)。
    """
    for i in range(M.shape[0]):
        if not np.any(M[i, :] > 0):
            j = int(rng.integers(M.shape[1]))
            M[i, j] = caps[cols[j]]


def _gen_comm(rng, cfg, caps, units, R, D, A, C) -> np.ndarray:
    """通信链路层: 行 = R,D,A 依次拼接, 列 = 每个 C 节点构成一条超边。

    论文 2.2.3(4) 规定任意两个 C 节点可直接通信, 其余节点两两之间的通信形式分三种;
    这里生成的是"节点挂在哪些 C 超边上", 边权取该 C 节点的能力值, 与图 4-7 的取值
    规律一致 (同一列内基本为同一个值)。
    """
    X = R + D + A
    M = np.zeros((len(X), len(C)))
    for j, c in enumerate(C):
        hit = rng.random(len(X)) < cfg.p_comm
        M[hit, j] = caps[c]
    # 每个节点至少挂上一个 C, 否则在 strict 模式下不可达
    for i in range(M.shape[0]):
        if not np.any(M[i, :] > 0):
            j = int(rng.integers(M.shape[1]))
            M[i, j] = caps[C[j]]
    return M


def _repair_infeasible_targets(rng, net: LayeredNetwork, rd_max_d: int = 3) -> int:
    """给零环目标补一条可行的 侦察-指控-打击 通路, 返回修补次数。

    三条覆盖约束(能被侦察/能被打到/受指控)分别成立, 不代表存在一条完整环:
    看到它的侦察节点, 与能打到它的打击节点的指控上级, 两者之间可能不通。
    实测漏掉本步时 15 架规模约 0.7% 的目标无解, 会让第 3 章的 f2 = max(CT) 直接爆。

    rd_max_d 跟本文成环主口径一致 (默认 3)。注意本函数按随机顺序试补并消耗 rng,
    改这个阈值会连带改变下游所有随机抽取, 因此批量对比的绝对值会整体漂移。
    """
    fixed = 0
    for _ in range(200):
        counts = net.ring_count_per_target(rd_max_d)
        bad = [i for i, c in enumerate(counts) if c == 0]
        if not bad:
            return fixed
        i = int(rng.choice(bad))
        t = net.T[i]
        done = False
        order = list(range(len(net.D)))
        rng.shuffle(order)
        for k in order:
            d = net.D[k]
            r_pool = [j for j, r in enumerate(net.R)
                      if net.comm_dist(r, d) <= rd_max_d]
            a_pool = [j for j, a in enumerate(net.A)
                      if net.cmd[j, k] > 0 and net.comm_dist(d, a) <= rd_max_d]
            if not r_pool or not a_pool:
                continue
            j = int(rng.choice(r_pool))
            m = int(rng.choice(a_pool))
            net.recon[i, j] = net.caps[net.R[j]]
            net.strike[i, m] = net.caps[net.A[m]]
            done = True
            fixed += 1
            break
        if not done:
            raise RuntimeError(
                f"目标 {t} 无法构造可行杀伤链; 请增大编队规模或调高连通概率")
    raise RuntimeError("目标可行性修补迭代超限")


def _gen_positions(rng, k: int, area: float, centroid=None,
                   kinds=None, standoff: float = 0.0) -> np.ndarray:
    """均匀采样我方/敌方初始位置。

    standoff > 0 时按"有人机后撤、无人机前出"沿目标质心方向径向平移,
    并夹回矩形内; 这一步只改变位置, 不改变拓扑与能力值。
    """
    pos = rng.uniform(0, area, size=(k, 2))
    if standoff and centroid is not None and kinds is not None:
        v = pos - centroid
        factor = np.array([1.0 + standoff if t == "manned" else 1.0 - 0.5 * standoff
                           for t in kinds])[:, None]
        pos = np.clip(centroid + v * factor, 0.0, area)
    return np.round(pos, 1)


def _gen_task_demands(rng, cfg: FormationConfig, m: int) -> dict[str, dict[str, float]]:
    """每个目标的三类任务资源需求: 侦察时间 RT、信息处理量 IC、火力资源 AF。

    刻意让一部分任务的总需求超过单节点上限, 逼出"必须协同"的情形 —— 论文案例 3
    的 1MA/5MR/10MA/11MR 就是这个作用。规模越大, 超出上限的比例越高。

    IC 是唯一不适用这条规则的: 原文假设(6) 规定决策任务只能由单个节点承担,
    它的可用上限永远等于 DT_max、不随候选数增长, 所以抬到上限之上不是"逼协同"而是
    造出一个任何规模都无解的任务。这里改成"贴着上限的压力测试" (夹在 0.95·DT_max 以内),
    随机数照抽不省 —— 抽法一变, 下游补边与坐标全变, 批量对比的数字会整体漂移。
    """
    out: dict[str, dict[str, float]] = {}
    for i in range(1, m + 1):
        rt = rng.uniform(*cfg.rt_range)
        ic = rng.uniform(*cfg.ic_range)
        af = rng.uniform(*cfg.af_range)
        # 三类各约 15% 的任务把需求抬到单节点上限之上, 强制协同
        if rng.random() < 0.15:
            rt = min(cfg.rt_max * 1.6, rt + cfg.rt_max * 0.6)
        if rng.random() < 0.15:
            ic = min(cfg.dt_max * 0.95, ic + cfg.dt_max * 0.6)
        if rng.random() < 0.15:
            af = min(cfg.af_max * 1.6, af + cfg.af_max * 0.6)
        # 未抬升的抽样值也可能本身就越过 DT_max (上限档位比需求区间低时), 一律夹回来:
        # 决策任务没有协同这条路, 越过就是永久无解。
        ic = min(ic, cfg.dt_max * 0.95)
        out[f"T{i}"] = {"RT": round(float(rt), 1), "IC": round(float(ic), 1),
                        "AF": round(float(af), 1)}
    return out
