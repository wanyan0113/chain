"""装备原始性能参数层 —— AdAHP 详细模式的数据底座。

论文第 2 章的能力值是两段式得来的:
    装备原始参数 (表 4-3 ~ 表 4-6)  ->  AdAHP 权重加权归一化  ->  能力值 [0,1]
阶段 A 完整走通了这条链; 阶段 B 的生成器原本跳过第一段、直接抽能力值,
那只能支撑阶段 C 的连通性对比, 支撑不了创新点 2.6 —— 因为"有人/无人的物理区别"
必须落在原始参数上, 落在能力值上就退化成了"随机数区间取高一点"。

本模块提供:
  1. 四类节点的指标定义 (物理量纲 + 固定归一化基准 + 单调性变换)
  2. 每种机型的参数偏向及其物理依据 (论文二.6 的差异化赋权)
  3. 采样与量化接口; 认知状态单独暴露, 作为后续疲劳衰减的作用点

两个刻意的设计选择:
  * **固定归一化基准**: 用下面声明的 (lo, hi) 当尺子, 不用"本次生成样本的 min/max"。
    否则 15 架与 500 架下同一套装备会算出不同能力值, 跨规模实验不可比。
    代价是极端参数会被截断到 [0,1], 已作为建模假设写明。
  * **单调性用显式 transform 表达** (identity / reciprocal / negate),
    不复用阶段 A 的 cost_mode 开关。阶段 A 里 cost_mode 是用来反推论文实际处理方式的,
    而论文对分辨率/准确度这类成本型指标没交代变换规则(README 第 9 条),
    详细模式这里按物理正确的方式做, 因此与论文 R 层那批能力值不逐位相同 —— 这是有意的。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# --------------------------------------------------------------------- 指标定义


@dataclass(frozen=True)
class Indicator:
    name: str
    lo: float               # 固定归一化基准下界 (物理量纲)
    hi: float               # 上界
    transform: str = "identity"   # identity | reciprocal | negate
    unit: str = ""
    discrete: int | None = None   # 非 None 时按等级取整, 如认知状态 1~5
    note: str = ""

    def transformed_bounds(self) -> tuple[float, float]:
        if self.transform == "reciprocal":
            return 1.0 / self.hi, 1.0 / self.lo
        if self.transform == "negate":
            return -self.hi, -self.lo
        return self.lo, self.hi

    def transform_value(self, x: np.ndarray) -> np.ndarray:
        if self.transform == "reciprocal":
            return 1.0 / x
        if self.transform == "negate":
            return -x
        return x


# 基准区间取自论文表 4-3~4-6 的观测范围并向外扩约 20%, 避免样本落在边界上退化。
R_INDICATORS: tuple[Indicator, ...] = (
    Indicator("空间覆盖率", 30, 600, unit="km", note="有效探测半径"),
    Indicator("空间分辨率", 0.3, 2.0, transform="reciprocal", unit="m", note="越小越好"),
    Indicator("空间准确度", 0.5, 1.5, transform="reciprocal", unit="m", note="越小越好"),
    Indicator("光谱覆盖率", 1e6, 2e8, unit="nm", note="区间型, 存带宽"),
    Indicator("光谱分辨率", 0.6, 1.0, transform="reciprocal", unit="nm", note="越小越好"),
    Indicator("光谱准确度", 0.6, 1.0, transform="reciprocal", unit="nm", note="越小越好"),
)

D_INDICATORS: tuple[Indicator, ...] = (
    Indicator("信息处理速度", 80, 250, unit="Mbps"),
    Indicator("信息处理准确率", 0.70, 0.99, unit=""),
    Indicator("发送功率", 30, 60, unit="dBm"),
    Indicator("接收灵敏度", -60, -25, transform="negate", unit="dBm", note="取反后越大越好"),
    Indicator("吞吐量", 80, 260, unit="Mbps"),
    Indicator("认知状态", 1, 5, discrete=5, note="1~5 级, 疲劳衰减的作用点"),
)

A_INDICATORS: tuple[Indicator, ...] = (
    Indicator("有效射程", 100, 600, unit="km"),
    Indicator("射击精度", 2, 12, transform="reciprocal", unit="m", note="CEP, 越小越好"),
    Indicator("战斗部威力", 0.50, 0.90, note="归一化毁伤能力"),
)

C_INDICATORS: tuple[Indicator, ...] = (
    Indicator("发送功率", 35, 55, unit="dBm"),
    Indicator("接收灵敏度", -60, -35, transform="negate", unit="dBm"),
    Indicator("传输频率带宽", 40, 75, unit="GHz", note="区间型, 存带宽"),
    Indicator("天线增益", 2, 12, unit="dB"),
    Indicator("吞吐量", 100, 250, unit="Mbps"),
)

INDICATORS: dict[str, tuple[Indicator, ...]] = {
    "R": R_INDICATORS, "D": D_INDICATORS, "A": A_INDICATORS, "C": C_INDICATORS,
}


# --------------------------------------------------------- 机型参数偏向 (二.6 核心)
# 偏向量 = 该指标在"归一化量程"上的偏移, 与物理量纲和单调方向解耦 (正 = 更优)。
#
# 【为什么这些数字是这么定的】
# 全部对齐论文表 4-3 / 表 4-5 的实测排序。原文按机型给出的参数排序是:
#   空间覆盖率   预警机500 > 侦察机100 > 无人侦察60  > 察打一体45      (越大越好)
#   空间分辨率   侦察机0.5 > 预警机0.9 > 无人侦察0.95 > 察打一体1.5     (越小越好)
#   空间准确度   察打一体0.7 > 无人侦察0.95 > 侦察机1.0 > 预警机1.2     (越小越好)
#   光谱覆盖率   预警机1.5e8 > 侦察机1.25e7 > 无人侦察9e6 > 察打一体2.5e6
#   光谱分辨率   侦察机0.7 > 察打一体0.8 > 无人侦察0.9 > 预警机0.95     (越小越好)
#   光谱准确度   侦察机0.7 > 察打一体0.8 > 无人侦察0.9 > 预警机0.95     (越小越好)
#   有效射程     战斗机483 > 巡航导弹223 > 察打一体165                  (越大越好)
#   射击精度CEP  察打一体3 > 巡航导弹6 > 战斗机7.3                      (越小越好)
#   战斗部威力   战斗机0.767 > 巡航导弹0.733 > 察打一体0.725            (越大越好)
#
# 关键结论: **原文数据里无人机唯一占优的只有"精度"两项(空间准确度、射击精度)**,
# 传感器孔径与武器量程都是最弱。所以本表不再假设"无人机传感器/火力更强",
# 有人/无人的差异改由三处承载: 精度(原文支持) + 认知状态(原文无对照, 属假设)
# + 疲劳/通信依赖/战损容忍(原文完全没建模, 才是本文的增量)。
# 该排序由 tests/test_equipment.py::test_type_ordering_matches_paper_tables 机器守护。
TYPE_BIAS: dict[str, dict[str, float]] = {
    "预警机": {
        "空间覆盖率": 0.35, "光谱覆盖率": 0.32,          # 大型雷达阵面 + 大功率供电
        "空间分辨率": 0.20,
        "空间准确度": -0.25, "光谱分辨率": -0.20, "光谱准确度": -0.20,  # 孔径大但精修不足
        "信息处理速度": 0.35, "吞吐量": 0.30, "发送功率": 0.20,
        "认知状态": 0.30,                                 # 机组多人协同研判
    },
    "侦察机": {
        "空间覆盖率": 0.20, "光谱覆盖率": 0.22,
        "空间分辨率": 0.30, "光谱分辨率": 0.30, "光谱准确度": 0.30,   # 三项分辨率/准确度全场最优
        "空间准确度": -0.05,                              # 但这项次于察打一体与无人侦察
        "认知状态": 0.20,
    },
    "战斗机": {
        "认知状态": 0.35, "信息处理速度": 0.25,           # 人类飞行员研判与抗干扰
        "有效射程": 0.30, "战斗部威力": 0.15,
        "空间覆盖率": -0.10,                              # 生命维持抢占载荷空间
        "射击精度": -0.20,                                # 过载限制大, CEP 最差
    },
    "无人侦察机": {
        "空间覆盖率": 0.05, "光谱覆盖率": 0.06,
        "空间分辨率": 0.10, "空间准确度": 0.15,
        "光谱分辨率": 0.05, "光谱准确度": 0.05,
        "认知状态": -0.40, "信息处理速度": -0.25,         # 自主等级有限(原文无对照, 属假设)
    },
    "察打一体无人机": {
        "空间准确度": 0.30, "射击精度": 0.30,             # 原文唯一支持的无人机优势: 精度
        "光谱分辨率": 0.15, "光谱准确度": 0.15,           # 低速长航时贴近目标, 光学条件好
        "空间覆盖率": -0.20, "光谱覆盖率": -0.18, "空间分辨率": -0.25,  # 孔径最小
        "有效射程": -0.25, "战斗部威力": -0.05,           # 量程与威力原文均为最低
        "认知状态": -0.35, "信息处理速度": -0.20,
    },
    "巡航导弹": {
        "有效射程": 0.10, "战斗部威力": 0.08, "射击精度": 0.10,
    },
    "中继无人机": {
        "天线增益": 0.22, "吞吐量": 0.20, "传输频率带宽": 0.18,
        "发送功率": 0.10,
        "认知状态": -0.45, "信息处理速度": -0.30,
    },
}


# --------------------------------------------------------------------- 采样与量化
def inverse_transform(ind: Indicator, t: np.ndarray) -> np.ndarray:
    if ind.transform == "reciprocal":
        return 1.0 / t
    if ind.transform == "negate":
        return -t
    return t


def sample_params(rng: np.random.Generator, layer: str, type_name: str,
                  k: int, spread: float = 0.30) -> np.ndarray:
    """为 k 个同机型节点采样该层指标, 返回 (k, n_indicators) 的物理量。

    做法: 在归一化尺度上先取一个带机型偏移的分数 u, 再反变换回物理量。
    这样偏向量与量纲、正负、单调方向都解耦, 同机型个体之间仍有 spread 幅度的抖动。
    """
    inds = INDICATORS[layer]
    bias = TYPE_BIAS.get(type_name, {})
    out = np.empty((k, len(inds)))
    for j, ind in enumerate(inds):
        tlo, thi = ind.transformed_bounds()
        u = np.clip(rng.uniform(0.5 - spread, 0.5 + spread, size=k) + bias.get(ind.name, 0.0),
                    0.0, 1.0)
        phys = inverse_transform(ind, tlo + u * (thi - tlo))
        if ind.discrete:
            phys = np.clip(np.rint(phys), 1, ind.discrete)
        out[:, j] = phys
    return out


def all_indicator_tables() -> list[dict]:
    return [row for layer in ("R", "D", "A", "C") for row in indicator_table(layer)]


def all_bias_tables() -> list[dict]:
    return [{"机型": t, "指标": k, "归一化量程偏移": v}
            for t, d in TYPE_BIAS.items() for k, v in sorted(d.items())]


def normalize_fixed(layer: str, raw: np.ndarray) -> np.ndarray:
    """按固定基准归一化, 每列结果落在 [0,1]。"""
    raw = np.atleast_2d(np.asarray(raw, dtype=float))
    out = np.empty_like(raw)
    for j, ind in enumerate(INDICATORS[layer]):
        t = ind.transform_value(raw[:, j])
        tlo, thi = ind.transformed_bounds()
        out[:, j] = np.clip((t - tlo) / (thi - tlo), 0.0, 1.0)
    return out


def score(layer: str, raw: np.ndarray, weights: np.ndarray) -> np.ndarray:
    return normalize_fixed(layer, raw) @ np.asarray(weights, dtype=float)


def cognition_column(layer: str) -> int | None:
    """认知状态在该层指标表里的列号; 只有决策指控层有这一项。"""
    for j, ind in enumerate(INDICATORS[layer]):
        if ind.name == "认知状态":
            return j
    return None


def apply_cognition_fatigue(layer: str, raw: np.ndarray, tasks_done,
                            decay: float = 0.90, floor: float = 1.0) -> np.ndarray:
    """按已承担的决策任务数衰减认知状态, 返回新的参数矩阵 (不改原数组)。

    这是创新点 2.6 的作用点: 疲劳不直接乘在能力值上, 而是乘在"认知状态"这个
    有物理含义的等级上, 再经 AdAHP 链条重新算出能力值。
    论文 2.2.1 已声明认知状态可由生理/脑电/血氧参数实时评估[66], 所以这个
    衰减量是可解释、可测量的, 不是凭空给能力值打折。

    下游链条: 能力值下降 -> 决策时间 DT = IC / Ability_I (式 3-1) 变长
    -> 闭环时间指标 CT 变大 -> 目标函数 f2 自动受罚, 无需为此新增机制。
    """
    j = cognition_column(layer)
    if j is None:
        raise ValueError(f"{layer} 层没有认知状态指标, 无法施加疲劳衰减")
    out = np.array(raw, dtype=float, copy=True)
    k = np.clip(np.asarray(tasks_done, dtype=int), 0, None)
    ind = INDICATORS[layer][j]
    hi = ind.hi if ind.discrete is None else float(ind.discrete)
    out[:, j] = np.maximum(floor, np.minimum(hi, np.rint(out[:, j] * (decay ** k))))
    return out


def fatigue_curve(layer: str, raw: np.ndarray, row: int, weights: np.ndarray,
                  max_tasks: int = 8, decay: float = 0.90):
    """给出某个决策节点从 0 到 max_tasks 个任务的能力值与决策时间放大倍数。"""
    base = float(score(layer, np.asarray(raw)[row:row + 1], weights)[0])
    curve = []
    for k in range(max_tasks + 1):
        dec = apply_cognition_fatigue(layer, np.asarray(raw)[row:row + 1], [k], decay)
        c = float(score(layer, dec, weights)[0])
        curve.append((k, c, base / c if c > 0 else float("inf")))
    return base, curve


def paper_ordering() -> dict[tuple[str, str], list[tuple[str, float]]]:
    """从论文表 4-3 / 表 4-5 反推"每种机型的该指标谁强谁弱"。

    不写死排序, 直接从 paper_case 的原始参数表算: 同一机型的节点参数取均值,
    按本模块声明的 transform 翻正后降序排列。这样原文数据若被修正, 本函数自动跟随,
    测试不会变成"把结论钉死在代码里"。
    """
    from . import paper_case as pc

    def scalar(v):
        if isinstance(v, (tuple, list)) and len(v) == 2:
            return abs(float(v[1]) - float(v[0]))
        return float(v)

    node2type: dict[str, str] = {}
    for _uid, label, _manned, nodes in pc.UNITS:
        for nid in nodes.values():
            node2type[nid] = label

    out: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for layer, nodes, raw in (("R", pc.R_NODES, pc.R_RAW), ("A", pc.A_NODES, pc.A_RAW)):
        for j, ind in enumerate(INDICATORS[layer]):
            by_type: dict[str, list[float]] = {}
            for i, n in enumerate(nodes):
                v = scalar(raw[i][j])
                t = float(ind.transform_value(np.array([v]))[0])
                by_type.setdefault(node2type[n], []).append(t)
            means = {k: float(np.mean(v)) for k, v in by_type.items()}
            out[(layer, ind.name)] = sorted(means.items(), key=lambda x: -x[1])
    return out


def generated_ordering(n_units: int = 400, seed: int = 2023) -> dict[tuple[str, str], list[tuple[str, float]]]:
    """用生成器实际产出的参数算同样的排序, 供与 paper_ordering() 对照。"""
    from .generator import FormationConfig, generate

    net = generate(FormationConfig(n_units=n_units, seed=seed, param_mode="equipment",
                                   uav_command_ratio=1.0))
    out: dict[tuple[str, str], list[tuple[str, float]]] = {}
    for layer in ("R", "A"):
        nodes = getattr(net, layer)
        if not nodes:
            continue
        X = net.params[layer]
        types = [net.node_type[n] for n in nodes]
        for j, ind in enumerate(INDICATORS[layer]):
            by_type: dict[str, list[float]] = {}
            for i, t in enumerate(types):
                # 必须与 paper_ordering 同样先做 transform, 否则"越小越好"的指标会排反
                by_type.setdefault(t, []).append(
                    float(ind.transform_value(np.array([X[i, j]]))[0]))
            means = {k: float(np.mean(v)) for k, v in by_type.items()}
            out[(layer, ind.name)] = sorted(means.items(), key=lambda x: -x[1])
    return out


def indicator_table(layer: str) -> list[dict]:
    """导出成论文可直接放的表: 指标名 / 量纲 / 固定基准区间 / 单调性。"""
    return [{"层": layer, "指标": i.name, "量纲": i.unit,
             "基准下界": i.lo, "基准上界": i.hi,
             "单调性": {"identity": "越大越好", "reciprocal": "越小越好(取倒数)",
                        "negate": "取相反数后越大越好"}[i.transform],
             "备注": i.note} for i in INDICATORS[layer]]
