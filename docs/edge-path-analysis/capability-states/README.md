# 成员＋能力共用节点：转换、分析与验收

日期：2026年12月5日。状态：已实现新的能力状态转换入口，实际共享协调案例与分析通过。

## 节点定义

本次按用户确认的规则实现：**在同一分析场景下，同一成员＋同一项能力对应一个能力节点；多个任务引用它。同一成员的不同能力分别建节点。**

节点键为 `(scenario, subject, canonical_capability_uri)`，稳定ID由这三个字段生成，任务ID、链ID和环节ID不参与节点身份。任务引用保存在 `task_references`，同时输出任务到能力节点的反向引用。模型的成员主体也按成员统一：同一成员的两个能力节点可以指向同一个成员主体，但仍是两个能力状态。

能力身份从最终选中计划的明确需求及成员通过筛选/本体能力证据取得。能力名称仅在源报告有明确规范URI绑定时解析；不按显示名称相似度、角色或成员ID单独合并。不同成员具备同一能力也保持不同节点。

单成员多环节支持沿用现有顺序计划；**同一环节多个成员共同执行继续排除**。同一场景代表共同的状态解释；需要不同独立状态的时段或条件，应明确另建分析场景，不能偷偷按任务复制同一个能力节点。

## 依赖与FDNA语义

本次不把通信关系直接视作功能依赖。相邻已选执行环节与有效通信依据提出能力依赖候选，候选须明确登记供需含义并确认后才导出。一个环节需要多项能力时，每项能力分别建节点，具体哪些能力对之间构成依赖仍由逐边审查决定。

多个任务引用同一能力对时，图中只导出一条边，来源中保留所有任务和环节证据。**FDNA按唯一供给能力的并集计算，不按任务引用次数重复加权。** 接收能力在每个基准只有一个SE，全部已批准上游能力共同参与该状态的递推，所有下游使用同一状态值。

这意味着共享协调能力依赖多个探知能力、又支撑多个具现能力时，一项上游变化可能经共同状态影响多个任务。这是新能力状态模型的显式依赖与聚合假设，不能直接套用旧任务产品模型的参数。原来的节点干预算法只钳制一项能力，并不自动钳制同一成员的其他能力或模拟整成员物理失效。

节点合并后形成自环或有向环时明确拒绝，首版仍只支持DAG；不删除边、静默拆节点或改成按任务状态来绕开。结构中心性仍为有向无权计算，每边距离1，alpha/beta不作为边权。

## 使用入口

新增 `capability-state-review-1` 映射格式，正式入口为：

```powershell
.\.venv\Scripts\python.exe -B -m fdna.bridge_intake draft-capabilities --report your-design-report.json --scenario your-analysis-scene --output-dir generated/capability-draft-new
```

草稿自动生成成员＋能力节点、任务引用及依赖候选，全部待确认；`preflight`显示blocked是正常状态。确认节点定义、边的能力供需含义、唯一供给并集口径后，在 `review_gate`、`states[].review_status/review_note`、`reviews[].status/rationale` 中登记。状态指标可以为null，表示尚未登记，不影响已确认拓扑的导出。

```powershell
.\.venv\Scripts\python.exe -B -m fdna.bridge_intake check --report your-design-report.json --mapping reviewed-mapping.json --output-dir generated/capability-check-new
.\.venv\Scripts\python.exe -B -m fdna.bridge_intake compile --report your-design-report.json --mapping reviewed-mapping.json --output-dir generated/capability-compiled-new
```

输出目录须不存在或为空。编译产物包括拓扑、审查及来源依据、能力状态CSV、任务引用JSON、节点语义说明，以及 `model_template.json`。模板中的alpha/beta保持null，不编造SE或评价权重。若只做结构分析，可将 `{"model": <模板对象>, "mapping": <衔接依据侧车>}` 作为直接输入导入现有网页，或通过独立结构CLI提取拓扑。

编译及分析导入会核对场景、规范能力URI、成员、节点ID、类型与双向任务引用。源报告改变时须重新生成或审查映射；不能把旧任务产品节点的数值、基准或权重直接按ID拼接进新图。

同一末端能力被多个任务引用时，也不自动复制评价目标或推导权重；FDNA目标仍按唯一能力节点明确登记。任务层的优先级如何汇总为该权重，需要在具体分析配置中说明。

旧 `draft` 和 `bridge-review-1` 保留给历史任务产品案例复跑；它们不代表本次确定的新节点语义，不能混称同一个模型。新的能力网应使用 `draft-capabilities`。

## 实际生成案例

```powershell
.\.venv\Scripts\python.exe -B -m workflow_tools.verify_capability_states --output-dir generated/capability-states-new
```

本次实际输出在 `generated/capability_states_20261205_final/`。脚本重新调用原设计CLI、HermiT及规范RDF检查，三个任务确实均选中同一个协调成员C_shared，再通过新通用转换器导出**7能力节点、6依赖边、一个连通分量**。没有手工把任务产品图压缩成成员图，也没有额外添加共同条件根节点。

共同协调能力的规范URI为 `http://example.org/arcaneweb#RapidResponseCoordinationCapability`，节点只有一个、任务引用三个。它的入度3、出度3、原始介数9、归一化介数0.3，上下游修正接近性均0.5，与手算一致。本案例每个成员只用到一项能力，因此拓扑恰好与成员投影相同；一般情况下同成员多能力会产生多个节点，不能把两种网等同。

只有模拟实验步骤显式赋值alpha=.6、beta=80，以及根能力SE为30、70两个基准；三个末端具现能力等权。共享协调能力保留比例为0时，三个下游具现能力都分别下降34.8或49.2点，整网损失为0.348、0.492，平均0.42。源指标及参数均为模拟声明，不构成真实业务或因果有效性证明。

网页预设新增“共享协调能力网 · 成员＋能力共用节点”，可直接重算节点、边、路径和结构对照。界面标注新节点语义、场景和单能力退化范围；节点明细包含能力URI及三个任务引用。长节点ID在图上缩略显示，悬浮标题和明细保留完整值。

## 验收记录

最终180项相关测试通过：

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_capability_state_bridge tests.test_shared_coordinator_case tests.test_bridge_cross_chain tests.test_bridge_intake tests.test_equipment_bridge tests.test_bridge_ordered_steps tests.test_fdna_graph_analysis tests.test_capability_structure_web tests.test_fdna_node_analysis tests.test_edge_analysis_lab tests.test_fdna_edge_analysis tests.test_experiment_lab tests.test_member_analysis_lab tests.test_excel_entry tests.test_unified_excel tests.test_evidence_web -q
```

新专项覆盖同能力跨任务共用、同成员不同能力、显式别名、不同场景、范围子集、未知能力证据、状态/任务引用篡改、重复边去重并保留来源、待审不导出、缺少连接、顺序环节、合并成环拒绝、模板参数未知、共享能力影响所有分支、退化一项不自动影响同成员另一项，以及同环节多人拒绝。

实际案例独立核验FDNA边/路径92个状态、644个节点值；节点干预另核验70个状态、490个值，最大标量误差约 `1.42e-14`。结构指标与现有独立实现核验通过。

```powershell
node workflow_tools/check_edge_analysis_browser.mjs --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' --profile tmp/capability_states_browser_20261205_final --output-dir generated/capability_states_browser_20261205_final --url http://127.0.0.1:8772 --fitted-dir generated/graph_business_20261205_release/frozen_fits/inputs --capability-states true
```

独立无头Edge验证新预设、7节点/6边连通性、单一共享能力、三个任务引用及共同退化响应，并复查原网页流程。截图经目视检查，不称为原生交互浏览器人工验收。

- [实际源设计报告](evidence/design-report.json)
- [转换与数值核验摘要](evidence/verification.json)
- [浏览器记录](evidence/browser-check.json)
- [共享能力网络图](evidence/network.png)
- [能力退化与任务引用](evidence/degradation.png)
- [手机布局](evidence/mobile.png)

运行前HEAD为 `835114a`，当时源码以产物保存的文件摘要为准，最终版本由Git提交记录。本次不实现同环节多人执行、整成员故障、加权中心性、级联失效或实验数据自动发现拓扑。
