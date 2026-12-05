# 奥术网设计工具

任务流程扩展依据[扩展链任务书](扩展链任务书.txt)，[第一阶段需求分析与总体设计](docs/task-flow/phase1/README.md)保留最初的设计与验收边界。

[第二阶段活动与状态模型](docs/task-flow/phase2/README.md)提供正式JSON契约、有限实例化、三值状态语义及`python -m task_flow check`预检查。[第三阶段有界流程搜索](docs/task-flow/phase3/README.md)提供`python -m task_flow plan`、首解恢复及边界内枚举。[第四阶段独立验证](docs/task-flow/phase4/README.md)提供`verify`与`plan --verify`。[活动流程到法器组网桥接](docs/task-flow/design-bridge.md)新增`python -m task_flow.design_bridge`，实际完成规划、独立重放、显式映射、HermiT推理、资源组网及失败后搜索其他流程；支持受限顺序结构，选择首个资源可行流程组合，不宣称所有活动流程全局最优。旧链网入口和FDNA流程保留。[当前阶段总览](docs/task-flow/STATUS.md)。

本地运行：外置OWL知识 → HermiT分类与具名关系推理 → JSON业务规则 → 成链、评分及资源约束下组网。无需AI API。

[通用成员耗时与中继路径配置](docs/task-flow/team-execution.md)为原有团队入口增加可选execution配置，复用同一套任务规划、OWL筛选、成链和网络优化流程；不同案例只更换数据。旧固定区间配置继续兼容。新增测试采用合成数据与替代的推理证据，尚未执行十五实体案例。

[正常最优网与静态主备需求及核对表](docs/task-flow/normal-primary-standby.md)定义第一阶段边界，并实现可选primary_standby组织方式：正常选优时每环节仅一个执行对象，直接读取对象指标；选中全网后附加有序静态备用，不改变正常评分，不实现故障切换。旧能力互补模式保留。

[多环节最终实验：迷雾裂隙稳定](docs/rift_multistep_demo.md)提供同场景三、四、五环节链网、完整运行命令、独立评分与穷举对照，以及资源/连接/未知数据反例。可运行 `python -B -m workflow_tools.verify_rift_multistep_demo` 一键验收。

[跨流程联合优化实现与验收](docs/task-flow/joint-optimization/implementation-v1.md)已实现TFDO-DESIGN-1.0软件范围。新入口为 `python -m task_flow.design_bridge --mode joint_candidate_optimization`，须显式采用 `sequential_product_v2`。按任务汇总不同流程的候选链，冻结后统一评分，再进行资源约束组网；区分候选集最优、声明边界内最优和超限当前最好解。可运行 `python -B -m workflow_tools.verify_joint_optimization` 重跑实际验收。原始精度模型的业务有效性仍待验证。

## 启动与验证

依赖见 `requirements.txt`、`requirements-reasoner.txt`；本体推理需要PATH中的Java。

```powershell
# 启动Excel网页入口
powershell -NoProfile -ExecutionPolicy Bypass -File .\启动Excel演示.ps1

# 独立运行某个场景
.\.venv\Scripts\python.exe -B -m design run design/examples/knowledge_driven_demo.json --output-dir generated/knowledge_check --require-canonical

# 回归测试
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

网页地址：`http://127.0.0.1:8765`。模板位于 `excel_entry/templates/`。

## 保留的核心文件

| 路径 | 用途 |
| --- | --- |
| `arcane_ontology.ttl` | 主本体 |
| `knowledge/*.ttl`、`knowledge/*.json` | 外置本体及业务规则 |
| `data/`、`source_mappings/`、`adapter_mappings/` | 原始数据、来源记录及映射 |
| `design/`、`adapters/` | 规则、OWL推理、设计及导出 |
| `tests/` | 自动化验证 |

输出目录中 `design_report.json` 为完整结果，`design_summary.md` 为摘要。`reasoning_input.ttl` 含完整知识与场景，可用Protégé打开并启动HermiT；场景个体有“任务：…”等标签。`reasoning_result.ttl` 仅含回流的具名结果，不能代替完整本体。设计完成且严格检查通过时生成 `design.ttl`。

示例用于验证程序机制，不代表文章全部真实实验复现。最优性限定于声明的输入、约束与评分政策；同分时选中结果不表示唯一最优。

## 文章案例记录与实现范围

文章案例页 `/article-case` 仅展示原始字段、原文分数和正文明确给出的链结构。已移除距离除以速度、探知精度乘锁定率和成本代理值参与自动评分的处理；不计算案例执行指标，不重新排序或宣称验证原文最优链。原始数据继续保留在 `data/article_design/reference_evaluation.json`，报告使用 `reported_score` 记录原文分数，程序的 `metrics`、`score` 为null，状态为 `reference_recorded`。CLI使用 `python -B -m design reference-case --output-dir generated/article-reference`；旧命令 `reproduce-case` 作为兼容别名，也只导出原文记录。

通用链网设计继续使用明确输入的耗时、精度和成本，按原三阶段汇总、归一化及加权公式计算；可变环节模式使用显式声明的工程汇总方式。缺少指标时不以案例原值或原文分数代填，不能据此选出最优网络。移除案例自动推算不改变本体推理、规则筛选、表10剪枝或通用设计评价流程。

| 文章部分 | 当前实现 | 范围与待完成内容 |
| --- | --- | --- |
| 第一部分：本体建模 | 主本体、任务与能力及法器分类、属性与关系；支持本地OWL知识扩展及HermiT推理 | 已有知识表示和推理实现，不表示每项原文属性都已转化为设计约束 |
| 第二部分：任务—能力—法器映射 | 外置JSON规则与OWL结论共同筛选；未知事实保留未知 | 新机制、规则运算符或角色仍需程序扩展 |
| 第二部分：成链与评价 | 传讯、距离、统筹检查；显式输入指标后计算三阶段评价、归一化及加权评分 | 单对象顺序模式与团队能力互补模式分别有明确契约；团队融合质量须外部提供，多环节汇总属于工程扩展 |
| 第二部分、表10：聚链成网 | 资源与时间约束、表10完整核验、部分确定失败条件的提前剪枝；保留穷举对照 | 固定开始时间，不自动调度；有相关未知组合或搜索触限时不宣称最优；详见网络搜索说明 |
| 第三部分：案例与表13 | 原始数据和疑点留存、原文分数展示、正文两条链结构展示 | 已停止自动复算案例评分；尚未独立完成原始数据筛选、完整六任务组网或动态仿真复现 |

## 场景属性参与本体推理

在输入的 `knowledge.fact_mappings_file`（Excel设置“本体事实映射文件”）指定knowledge目录内的JSON文件，例如：

```json
{"mappings":[{"id":"height","kind":"target","field":"operating_height","property":"http://example.org/arcaneweb#targetAltitudeFt","datatype":"decimal","unit":"ft","source_refs":["字段定义来源"]}]}
```

对应任务的 `attributes.operating_height` 填 `{"value":1000,"unit":"ft"}`。`kind` 可为task、target或artifact；target从所属任务的attributes读取。属性须在本体声明为数据属性；支持string、boolean、decimal、integer、double，数值必须声明单位，不自动换算。映射默认 `required:true`，缺失、类型或单位不符会记录unknown并阻塞相关任务或法器；明确可选字段才设置false。

修改场景事实、OWL分类公理、字段映射或JSON规则可改变结果，无需修改Python。程序仍固定三种角色、评价机制和规则运算符；新增这些机制仍需改程序。具名推理结果回流范围为类型及requiresCapability、hasCapability、communicatesWith、orchestrates四种关系，尚非任意OWL结论的通用消费器。

`generated/` 与 `tmp/` 中的运行输出可重新生成；清理它们不影响源代码和知识文件。再次运行仍会按需生成报告。

## 网络搜索

原有时间、精度、成本公式与网络平均评分保持不变。`policies.network_search_method` 可选 `auto`（默认）、`exhaustive` 或 `branch_and_bound`。auto在组合数超过 `max_network_combinations` 时改用分支定界；穷举模式仍以该参数为硬上限。分支定界提前排除容量、库存、冷却、资源组及任务依赖冲突，用剩余任务最高分作上界，并保留同分按候选链编号选择的顺序。

`max_network_search_nodes` 默认1000000，限制分支定界访问节点数；触限抛出搜索上限错误，不返回已证明最优的设计。`network_search.optimality` 表示证明状态；剪枝模式的evaluated、feasible和rejections仅统计实际访问的完整候选或剪枝冲突，不代表全部可行方案数。Excel可选设置为“网络搜索方式”和“搜索节点上限”。

启用 `policies.article_table10:true` 时，显式选择 `branch_and_bound`，或auto超过网络组合上限，会在逐任务加入候选链时使用部分表10链协同条件剪枝：具现法器在整个计划中重复使用；同时共享探知法器时覆盖距离不满足严格大于；同时共享探知或协调法器时，最大标记数或最大解析目标数不严格大于目标数量总和。数量剪枝仅在全部任务目标数量已知时启用，以保留现有完整检查对未知总量的判断。仍使用固定整链 `[start,end)` 区间判定同时执行，不把间接重叠当成同时执行；不增加地理换算或自动调度假设，不用于可变环节顺序链。

只有添加后续链无法消除的确定失败才剪枝；未知前缀继续扩展，完整组合仍执行原表10检查。表10模式关闭评分上界剪枝（`score_bound_enabled:false`），避免跳过低分但可行性未知的组合；只要存在未被工程约束排除的未知完整组合，仍阻塞设计并报告 `optimality:not_proven`。规则界定可行性，原有评分与同分排序决定已知可行组合的优劣。`exhaustive` 保留为不剪枝的对照路径。

`network_search.pruned_table10` 记录表10剪掉的非完整前缀数，`table10_pruning` 按规则记录命中次数及原文来源；`article_table10.combinations` 只列实际访问的完整组合，不包含被剪子树。剪枝正确性的回归验证见 `tests/test_table10_pruning.py`：与笛卡尔积穷举逐项比较全部可行及未知组合、最优值和同分选择，覆盖严格边界、重叠区间、未知数量及搜索触限。这些是合成数据的软件验证，不是原文全部案例或仿真实验复现，也不构成对任意输入的经验性完整证明。

候选链使用 `plan.members`、`plan.connections` 和 `plan.resource_usage`，把成员集合、连接与容量/库存占用交给搜索模块。不启用任务序列时，仍使用原来的一探知、一协调、一具现模式及其公式。

## 可配置顺序任务序列

在 `knowledge.sequences_file` 指定knowledge目录内的JSON（契约见 `design/sequence_schema.json`）；Excel对应设置为“任务序列文件”。外置模板规定适用条件 `when`、环节 `steps`、`allow_nonadjacent_reuse`，顶层明确 `communication_model` 为directed或undirected，以及 `evaluation.mode`。模板、环节、评价和配置均须登记 `source_refs`。

每个环节填写id、activity、role、capabilities（具名能力完整URI）、min_level和source_refs；可选ontology_types引入OWL环节分类。非首环节须声明incoming_relation为communication或control，control仅适用于协调→具现。保留探知—协调—具现主线：observe起始，含decide，以act结束；至少三个环节，不再限定4至6个环节，也不自动增加评估。既可配置 `observe→decide→act`，也可配置 `observe→decide→decide→act`（探知→协调1→协调2→具现）。重复的decide均为协调，不要求拆为研判和决断。每环节只分配一个对象，相邻对象必须不同并可通联；非相邻复用由模板明确允许。未设置固定环节数上限，但仍受下述搜索工作量与候选数上限约束。

observe对应insight（探知）、decide对应coordination（协调）、act对应manifestation（具现）。为兼容既有配置保留可选assess（insight角色），只有模板显式填写才会参与执行；不使用评估时无需提供评估能力或指标。资源 `attributes.level_<activity>` 使用 `{"value":0.9,"unit":"1"}`，与环节min_level比较。`SequentialStepMission` 的类型和requiresCapability由HermiT实际推导，随后业务规则核验数值条件。stepTarget与整体任务hasTarget分开，避免把整体多角色能力需求强加给每个环节。

评价方式须显式选择：

- `feasibility_only`：只生成逐目标可行轨迹，成功状态为 `feasible_trajectories`；不评分、不选择同时可执行的网络、不导出选中设计RDF。可查看报告及reasoning_input/result。
- `sequential_product`：显式采用工程假设——环节耗时相加、精度相乘、每次执行成本相加，再接回原归一化、权重及网络搜索。各资源必须单独提供 `activity_metrics.<activity>`（duration_s、accuracy、cost），不沿用旧metrics。重复执行按次计成本和库存，按环节时间及冷却计资源占用。Excel可添加“环节指标”表，列为法器编号、活动、耗时秒、精度0至1、使用成本、成本单位。

新增 `insight_lock_product`：限定一次探知、一个或多个协调、一次具现；综合精度为探知精度×具现锁定率，协调指标只累计时间和成本，不补造协调精度或把它改成概率。时间、成本按所有环节累计，之后沿用原归一化和加权。多次探知/具现或评估环节不适用该模式。自动桥接使用经完整校验并纳入知识哈希的 `knowledge.sequences_inline`，与磁盘 `sequences_file`互斥。

报告中 `plan.steps` 给出顺序、执行对象、能力与时间；`sequence_generation` 记录搜索和剪枝。先筛选环节候选域，再深度优先回溯并即时检查连接，借鉴CPBS-MP；`max_sequence_search_nodes` 默认1000000，生成候选数仍受max_chain_combinations约束，触限报错，不返回截断集合。

顺序链生成借鉴新文章的逐环节搜索方法，主体保留原文探知—协调—具现结构及原有归一化和加权评分；不是新文章的数值实验复现，也不强制采用其流程。上述顺序模式每环节一个对象；同环节多成员能力互补由task_flow团队入口提供，融合质量须显式输入。共享物理实体可通过资源组约束表达，并不等于本体任意多角色建模。论文转化率、DEA配置评价和自动调度尚未实现。


## 给定网络的参数拟合与依赖分析

新增3/5输入恢复与诊断验证、通用DAG与多次SE数据入口、11节点18边独立模拟和依赖分析。使用说明见[应用工作流](fdna/NETWORK_WORKFLOW.md)。`generated/`保留为本地产物目录；汇报图表通过配置重建。

[瓶颈边与脆弱路径分析](fdna/EDGE_PATH_ANALYSIS.md)新增固定模型下的接收端供给质量受损、共同基准边排名、限制分支、局部路径增益及边集合联合受损分析。入口为 `python -B -m fdna.edge_analysis_io`；支持显式模型或既有冻结拟合报告，并提供独立标量与差分核验、三角色和多环节选中网集成案例。有限路径损失不相加，不包含备用切换和级联失效。

[网页操作说明](docs/edge-path-analysis/web.md)：综合工作台新增“瓶颈边与脆弱路径”页签，也可直接访问 `/experiment-lab/edge-analysis`。支持预设案例、模型或冻结拟合报告JSON导入、目标与受损条件设置、独立核验、交互详情和完整报告下载。
# 主用与备用故障恢复

[成员＋能力共用节点转换](docs/edge-path-analysis/capability-states/README.md)：新能力网按同一场景的成员＋规范能力URI建节点，多个任务共同引用；同成员不同能力分开。支持通用草稿、审查编译、任务引用和未知参数模板，实际共享协调案例自动生成7节点6边连通能力图，并接入网页分析。

[三任务共用协调成员核验](docs/edge-path-analysis/shared-coordinator/README.md)：实际推理与选网均选择同一协调成员，检查容量反例、共享身份和32项手算指标。分别保存成员投影、自动转换的独立任务产品模型及显式共同条件能力模型，不按成员ID强制合并状态；66项相关测试通过。

[三任务分叉汇合端到端案例](docs/edge-path-analysis/confluence-case/README.md)：新编本体与12个候选成员，实际推理生成三任务链网，再经显式跨链产品交付契约编译为9节点9边连通能力DAG，完成全部FDNA与结构分析；网页可直接选择该预设重算。映射、参数和SE均为合成假设。

[能力网统一图分析与FDNA对照](docs/edge-path-analysis/graph-analysis.md)：支持有向无权DAG的度、节点介数、上下游接近与调和中心性，独立结构入口及网页无需FDNA参数或SE样本；联合结果按模型和退化档位对照功能排名。每边距离为1，FDNA参数不作为边权，不合成总分。

[整体关键节点排名与实际案例验证](docs/edge-path-analysis/node-analysis.md)：节点输出退化按与边分析一致的目标和权重计算整网损失，支持共同基准、排名稳定性、逐节点响应、独立核验及网页查看。新增十五实体已选三任务计划预设，其FDNA映射与参数明确采用模拟假设。

通用入口已支持基于正常最优网的故障恢复仿真与整网备用方案排序，参见 [故障恢复说明](docs/task-flow/failure-recovery.md)。不涉及真实设备控制。
