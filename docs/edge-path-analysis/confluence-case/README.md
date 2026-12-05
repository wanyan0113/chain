# 三任务分叉汇合：从本体推理到能力网分析

验收日期：2026年12月5日。状态：实际从头运行通过，并完成网页操作验收。

## 案例设计

场景为共振裂隙的标定、调校与封缄。三个任务各有探知、协调、具现三个单成员环节，协调成员有快、慢两个备选；能力与角色由独立外置本体的等价类和限制公理经HermiT推得，再按通用的阶段匹配规则筛选。

| 任务 | 开始—完成时间（选中方案） | 选中成员 | 产出用途 |
| --- | --- | --- | --- |
| T1 标定 | 0—3秒 | O1、C1、F1 | 完成产品交付T2和T3 |
| T2 调校 | 6—9秒 | O2、C2、F2 | 消费T1产品，完成产品交付T3 |
| T3 封缄 | 12—15秒 | O3、C3、F3 | 汇合本任务探知、T1标定及T2调校产品 |

每任务生成2条候选链，共8种完整网络组合。独立复算时间、精度乘积、成本、归一化评分、时间约束和容量/库存约束，得到8种可行网络，选中结果与原引擎一致，均选择快协调成员。全程没有预先指定最终选中链。

能力网共9节点、9条依赖边，只有1个弱连通分量。F1产出节点出度2；C3协调产品节点入度3。详见 [案例输入与网络图](../../../data/fdna/three_task_confluence/README.md)。任务执行是有先后约束的，产品依赖图具有分叉、汇合；不声称实现并行多成员执行。

## 实际执行过程

```powershell
.\.venv\Scripts\python.exe -B -m workflow_tools.verify_confluence_case --output-dir generated/confluence_20261205_final
```

重新运行请使用新目录。程序依次完成：

1. 读取固定源输入，通过原设计CLI执行实际HermiT推理、成员筛选、成链和组网选优。
2. 导出规范RDF并执行原静态检查：0项ERROR、0项WARN。
3. 独立枚举8个网络组合并核验评分及资源/先后可行性。
4. 保存全待审的原始映射草稿，另登记明确的合成产品消费与跨任务交付假设，不把草稿直接作为正式依赖。
5. 经源输入绑定、产品匹配、链路、交付时序和已选网关系核查，编译9节点9边能力网。
6. 执行FDNA节点退化排名、瓶颈边、路径诊断、双边/累计组合及统一无权结构指标，并执行原独立核验。
7. 实际检查F1节点退化是否使T2和T3产出都下降，以及F1→C3供给质量退化是否使T3产生有限响应。验证包括数值影响，不止结构可达。

## 发现并处理的情况

**原转换器不支持跨任务链的能力产品依赖。** 原本会在跨链规则处明确拒绝，三个任务即使有业务先后关系，也不会自动连成FDNA网。本次为完成端到端案例，补充了显式跨链产品契约，保留原有审查门槛：

- 必须使用 `bridge-review-1`，绑定完整源报告；供需实例必须属于最终已选链。
- 每条跨链规则登记 `cross_chain`，包含 `before_task`、`after_task`、`source_input_sha256` 和 `availability_basis`。
- 编译时必须提供原始设计输入 `source_document`，对象摘要必须同时匹配设计报告与契约。
- 源输入必须有唯一的对应任务先后约束，最终已选网必须有一致的串行关系；供给任务完成加交付间隔不得晚于接收任务开始。
- 必须有未阻塞、距离范围通过的直接通信依据，并且生产者输出的产品标识确实被接收者输入消费。
- 未批准的关系不导出；不因共享成员、串行关系或结构可达自动增加依赖，不合并不同任务产品状态。

独立桥接CLI新增可选 `--source-document`：

```powershell
.\.venv\Scripts\python.exe -B -m fdna.bridge_intake compile --report generated/confluence_20261205_final/design/design_report.json --mapping data/fdna/three_task_confluence/mapping.json --source-document data/fdna/three_task_confluence/source_document.json --output-dir generated/confluence-compiled-new
```

映射必须与该次生成的完整报告摘要一致；如重跑产生不同报告，应使用新运行目录中 `inputs/mapping.json`，不能强套旧映射。

新编本体最初缺少5个类的显示标签，被原静态检查拦住；补齐标签后规范导出通过。未关闭检查或放宽WARN标准。

网页检查还发现跨多层、同高度的依赖边会与主链直线重叠，视觉上掩盖分叉。已将这种长跨度边单独绘成弧线，边集合和数值计算保持原语义，并在实际浏览器中复核可见性。

## 分析结果与核验

配置采用3个根SE基准、5个节点/边保留档位，主要排名为保留0。以下“损失”均为指定目标加权SE/100的绝对下降，不能直接当作实际失效概率或相对损失率。

本案例使用FDNA基础式，参数预先声明，不进行数据拟合。固定/自由δ兼容由既有回归及本次浏览器中的旧冻结模型案例覆盖，不把它们写成新案例的拟合结果。

| 节点产品状态 | 平均整网损失 | 名次 |
| --- | ---: | ---: |
| T1/F1 标定产出 | 0.56703333 | 1 |
| T2/F2 调校产出 | 0.49519167 | 2 |
| T3/F3 封缄产出 | 0.39784167 | 3 |

F1自身目标权重仅.2，但其退化也影响T2、T3，因此功能损失排名最高。这是声明参数与情景下的计算结果，不是实测结论。

| F1退化为0的基准 | T2产出SE下降 | T3产出SE下降 | 整网损失 |
| --- | ---: | ---: | ---: |
| baseline-0 | 55.70 | 49.20 | 0.545100 |
| baseline-1 | 42.70 | 60.055 | 0.594575 |
| baseline-2 | 58.95 | 39.45 | 0.561425 |

边损失前三为C1→F1、C2→F2、C3→F3，平均损失分别约.38703、.35119、.30784；跨任务边F1→C2排名第4，约.25519。节点输出钳制与接收端供给质量退化语义不同，不把两个表当作等成本干预比较。

登记范围内枚举18条非平凡路径，包含不同起点的后缀路径，不是18条独立业务链。路径联合损失仍按相同边数比较，不相加为独占贡献；局部导数与有限退化响应分别报告。

- 原FDNA独立重算：273个状态、2457个节点值，最大误差 `1.4210854715202004e-14`。
- 节点干预另独立核验135个状态、1215个节点值，最大误差同上。
- 结构独立核验9节点、360个数值，最大误差 `5.551115123125783e-17`；仍为有向无权图，每边距离1。
- 局部差分27项、路径乘积54项、完整路径增益和差分45项通过；完整增益和最大误差约 `7.02e-11`。
- 双边全枚举、累计对照与原报告校验同时通过；无未解决的数值核验失败。

## 回归与网页

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_bridge_cross_chain tests.test_bridge_intake tests.test_equipment_bridge tests.test_bridge_ordered_steps tests.test_fdna_graph_analysis tests.test_capability_structure_web tests.test_fdna_node_analysis tests.test_edge_analysis_lab tests.test_fdna_edge_analysis tests.test_experiment_lab tests.test_member_analysis_lab tests.test_excel_entry tests.test_unified_excel tests.test_evidence_web -q
```

162项测试全部通过，覆盖跨链契约缺失、源输入变化、任务不匹配、无先后约束、通信缺失/阻塞/越界、过早交付、产品不匹配、待审不导出及原功能兼容。

网页预设新增“三任务分叉汇合 · 完整推理生成案例”。实际无头Edge检查运行、9节点9边连通性、三项跨链证据、节点响应、18条路径及结构对照，并复查原案例、冻结模型、独立结构任务、下载和手机布局。

```powershell
node workflow_tools/check_edge_analysis_browser.mjs --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' --profile tmp/confluence_browser_profile_20261205_release --output-dir generated/confluence_browser_20261205_release --url http://127.0.0.1:8772 --fitted-dir generated/graph_business_20261205_release/frozen_fits/inputs --confluence true
```

## 保存的证据与边界

完整本地结果位于 `generated/confluence_20261205_final/`，含设计报告、规范RDF、知识快照、待审草稿、编译依据、模型、配置和全套分析产物。仓库保存源输入与冻结网页输入，以及下列验收证据：

- [完整源设计报告](evidence/design-report.json)
- [规范设计RDF](evidence/design.ttl)
- [端到端独立核验摘要](evidence/verification.json)
- [浏览器记录](evidence/browser-check.json)
- [连通分叉汇合网络](evidence/network.png)
- [关键节点与下游响应](evidence/node.png)
- [路径诊断](evidence/path.png)
- [结构与功能对照](evidence/structure.png)

本次重新执行了OWL和组网，不是复用十五实体历史报告。输入、知识与源码摘要随产物保存，运行前HEAD为 `9977fda`，当时实现以文件摘要为准。

产品消费、固定存储质量、交付间隔、FDNA参数和SE基准均为明确的合成假设，尚不构成实测业务或因果有效性验证。本次没有扩展同环节多成员执行、隐式状态合并、加权中心性、阈值级联或备用恢复。
