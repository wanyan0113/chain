# 成员网络关键节点与关联失效分析

本模块按`需要修改/成员网络关键节点识别与关联失效分析_任务书.md`实现。直接读取正常选中的成员网，保留实际成员、角色、任务活动实例及来源关系；不经过FDNA能力依赖网，不修改现有本体、规划、选网和恢复算法。

## 已实现的范围

| 内容 | 实现与边界 |
| --- | --- |
| 正常网读取 | 支持`task_flow.team_optimization`的主用备用报告及`task_flow`的联合规划报告；调用现有独立验证器检查来源 |
| 功能关系投影 | 目标源／汇按任务成对登记；每个工作保留活动实例，实际成员身份用于整体失效 |
| 概率输入 | 类型默认值＋逐边覆盖，必须有数值和来源；缺失、非有限值及同一关系冲突赋值报错 |
| 第一阶段 | 独立功能关系状态抽样／精确枚举，七类论文模板或显式自定义类型序列，物理成员R及目标效能 |
| 第二阶段A | 固定方案整体移除实际成员，检查任务损失；共享角色同步失效，任务依赖仍作为约束传播 |
| 第二阶段B | 单一成员运行中失效，调用既有恢复引擎与独立验证；分别比较无法恢复、尚未确定、恢复延迟与额外费用 |
| 对照与复核 | R与物理邻居度的初始静态排序移除曲线；独立状态／算术复核及有上限的排列枚举链搜索参考 |

不是自然语言任务提取，不生成新的成员能力结论，不将所有候选直接拼成可同时执行的网络。恢复阶段沿用原完整候选、固定流程及调度策略；没有扩展成任意流程重规划。

## 从自己的正常网开始

在项目根目录执行。输出目录必须不存在，避免覆盖结果。

```powershell
.\.venv\Scripts\python.exe -B -m task_flow.member_analysis --source-report <正常选网报告.json> --interaction-scope role_pair --prepare --output-dir generated/member-analysis-input-draft
```

输出`functional_network.json`和`待填写分析配置.json`。模板中任务权重、关系概率及来源为空，属于待填写输入，不能直接当作可运行数据。

填写配置后运行：

```powershell
.\.venv\Scripts\python.exe -B -m task_flow.member_analysis --source-report <正常选网报告.json> --interaction-scope role_pair --config <已填写配置.json> --output-dir generated/member-analysis-run
```

若来源是ZIP归档，明确指定内部报告名，例如：

```powershell
.\.venv\Scripts\python.exe -B -m task_flow.member_analysis --source-report docs/task-flow/observatory-attribute/evidence/full-run.zip --report-entry network/joint_report.json --interaction-scope activity_instance --prepare --output-dir generated/member-analysis-observatory-draft
```

恢复比较目前只支持原主用备用模式的成员计时报告，联合规划来源可以先完成固定网分析。多成员共同执行的环节不在本版范围内，输入会拒绝，不能悄悄取第一个成员。

## 两种抽样单位

`role_pair`：同一功能类型、相同角色端点及同一路由共用一个持续关系状态。跨任务复用该关系时，在同一次网络抽样中只抽一次。

`activity_instance`：各任务的每次具体功能交互单独抽样。仍然不是“为每条搜索出的链重新抽样”。

两种口径都是需要声明的模型假设。共享成员失效则无论选哪种口径，都按物理身份整体移除；一个成员有多个角色不会变成多个独立故障对象。

内部交接与信息传递分别登记。本示例显式设内部交接概率为1，表示不额外模拟内部交接随机故障；这不表示实际成员不会故障，也不是从零时延推导出概率为1。

## 指标及链计数

目标权重必须完整提供且和为1，不自动补等权或归一化。

论文式目标效能为“各目标至少有一条有效链的概率，按目标权重加权求和”。它不是全部任务同时完成的概率；后者另存为`all_tasks_completion_probability`。

物理成员R为“每个目标的存活链中包含该成员的条数期望，再按目标权重加权”。一个成员在一条链中承担多个角色，仍只计一次成员贡献；参与不同链则分别计数。R是贡献指标，不要求落在0～1，也不是成员故障概率。

必须区分两条统计口径：

- `paper_structure`：冻结功能图中满足指定类型模板的有向链，不声称覆盖原资源池所有可能链。
- `frozen_execution`：正常网中已通过原约束检查的执行链，保留跨任务前置依赖，不重新组合源候选。

搜索实现为类型域筛选、邻居一致性剪枝及有序单射回溯，是针对路径模板的Ullmann式匹配，不是任意形状子图同构工具。额外图边不使映射无效，即采用非诱导子图口径；同一任务、活动节点与边序列只计一次。目标源与汇必须属于同一任务。活动节点不能重复，物理成员可以重复。

先在完整图中搜索链，再按每次抽样的边状态过滤。边或成员失效只会删去已有路径，因此在完整搜索时，等价于每次重新搜索；触限时则只能报告已找到子集的下界和暂定排名。

论文七类链包含有限类型序列，不自动覆盖任意多环节任务。观测站4／5／6环节来源的默认七类模板只识别其中部分链，不能因此判定其他任务不可执行；可在配置中显式补充来源所需模板，输出会保存该扩展。

## 复跑十五实体示例

示例概率见`data/member_analysis/README.md`，均为人工模拟假设，与原环节精度及FDNA参数无关。

```powershell
.\.venv\Scripts\python.exe -B -m task_flow.member_analysis --source-report formation_generator/selected_small_case/runs/declared-work-optimization-v1/team_optimization.json --interaction-scope role_pair --config data/member_analysis/small_case_simulated_probabilities.json --recovery-scenario data/member_analysis/small_case_recovery_scenario.json --output-dir generated/member-analysis-demo-new
```

省略`--recovery-scenario`只运行第一阶段和第二阶段A。该场景未指定成员子集时，第二阶段B依次检验正常网使用的实际成员，每次只有一个成员失效，不是它们同时失效。

精确枚举对照可改用`data/member_analysis/small_case_exact_probabilities.json`；只在随机关系组数量不超过显式预算时运行，否则拒绝而不假装完成。

## 查看结果

| 文件 | 内容 |
| --- | --- |
| functional_network.json | 成员与角色映射、活动节点、功能关系、源候选及验证依据 |
| analysis.json | 逐边概率、抽样状态、两类链、成员贡献、固定网损失、排名和移除曲线 |
| member_ranking.csv | 论文结构口径下的物理成员R排名，允许并列 |
| recovery_comparison.json／csv | 同一事件下的固定安排与允许恢复比较；CSV仅在启用恢复阶段时输出 |
| recovery/*.zip | 逐成员完整恢复报告，内部为failure_recovery.json，含正常来源、调度、费用和独立核验 |
| summary.md | 可直接阅读的中文结果摘要 |
| manifest.json | 来源文件及输出文件SHA256；最终版本还记录实现文件SHA256 |

费用维持原报告单位。示例中的25.8等于展示的25,800模拟元；程序本身不会对所有背景一律乘1000。`additional_cost`是相对完整正常方案费用的净差额，可能因场景不同而为负，不等于故障前已发生的费用。

`recovery_latency_s`表示故障发现到全部任务完成的时长；不受影响的方案也可能有剩余执行时间。`completion_delay_s`才是相对正常完成时刻的增加量，不把这两者混称为恢复额外延迟。

静态移除假设成员整个方案期间不可用；运行中故障会保留可用的已完成工作，两者不能只比较一个分数。成员恢复难度分别按是否有完整恢复网、恢复完成延迟、额外费用描述，不强造一个没有依据的混合总排名。搜索未完成不归入已证明无法恢复。

## 验证与限制

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_member_criticality tests.test_member_recovery_comparison tests.test_failure_recovery tests.test_experiment_lab tests.test_precision_route_demo
```

测试包含可手算的小网络、共享关系、重复角色、共享成员、时间边界、源报告变更背景、搜索上限、非法概率、任务依赖与原恢复模块回归。独立验证器通过状态记录重新计算贡献和移除损失；链搜索另用有上限的排列枚举复核，未覆盖全部参考枚举时明确记录。

累计移除曲线使用起始排名，不声称每移除一个节点后都重新计算自适应排名。首版只提供R与物理邻居度对照，未实现论文所有中心性方法，也未复现原论文案例全部数值。成员聚合、活动实例展开与路径中继资源计数均有明确扩展口径。

随机成员可用性、连续故障、维修与真实数据校准尚未作为本轮功能交付；FDNA分析入口保持原样。

## 网页入口

启动原服务后，访问 `http://127.0.0.1:8877/experiment-lab/member-analysis`，也可从原实验页点击“03 关键成员分析”。默认读取已保存且独立验证的十五实体正常网分析，不会打开页面就重新计算。

页面展示正常网、物理成员并列排名、固定计划移除损失及第17秒逐成员故障恢复对照。点击排名行可查看全部关联角色及受影响任务。恢复结果中的费用保留原报告单位，页面明确注明单位换算；静态移除与运行中故障不能混为同一实验。

修改完整JSON配置中的类型概率、任务权重、抽样方法或预算后，点击“重新分析”。可选勾选重新计算逐成员恢复对照；不勾选时新结果不会附带旧恢复表。结果保持正常网SHA256绑定，源网改变会拒绝计算。通过 `?normal_job=已完成正常计算编号` 可分析原入口实际生成的其他正常网；规划报告支持固定网分析，恢复对照仍要求具有执行时间记录的主备报告。

网页配置设置资源上限，复杂分析建议使用CLI。新增网页测试包含来源变更拒绝、请求预算、非法路径、非有限时间、实际小样本计算和归档绑定；前端DOM测试检查物理身份、统计值与已保存结果标识。未进行真实浏览器的视觉与点击验收。
