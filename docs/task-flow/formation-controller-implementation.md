# 首版总控实现与验证边界

## 2026-12-20新增 三路流水调度

`task_parallelism`新增可选`scheduler`：`batch_v1`为缺省兼容模式，`pipeline_v1`为已验证固定三路流水。流水要求`workers: 3`并保留正数`min_available_memory_bytes`及`basis`。任务数量和名称不受三路并发限制，仍来自配置。

流水由`workflow_tools/formation_pipeline.py`和`formation_pipeline_state.py`执行，不依赖实验工作区和测试探针。对应原生修订验收提交后，其评分才可就绪；主线程负责准入、验收及提交，工作线程仅执行阶段动作。三路上限、内存准入、进程树监督、失败排空和配置顺序收集结果保持。调度模式写入Run定义，同Run禁止切换；旧定义缺少模式时按批次解释，旧配置仍有效。

根目录事件日志与摘要用于观察，成功流水还将精确字节副本放进联合选网修订的`scheduler/`并纳入该修订发布。阶段代码绑定包括调度器实现，评分继续只承接本Run有效原生证据。迁移验证见`优化时间/五分钟尝试/流水正式接入_20261220/`；之前的实验收益不能在集成时重复累计。

以下为原首版记录，各历史产物的当前留存状态以优化记录中的清理说明为准。

2026-12-13。最新正式15任务已在 `D:/formation-runs/formation-15-controller-incremental-20261213` 完成新目录全流程：40阶段发布、最终Run发布，状态 `completed_with_warnings`。本次评分承接同Run已提交原生核验证据，联合阶段显式使用`incremental_v1`，其余验收保留；数值结果与前两次一致。首次完整重核验运行及第二次优化运行均保留，详见[三次正式实跑对比](../../优化时间/第三次正式15任务实跑验收与耗时对比-20261213.md)。
设计基线仍见 [总控契约第0节](formation-controller-contract.md)。不以历史运行、只读预检或合成测试替代正式验收。

**通用性修正**：后续核对已移除具体15任务的代码锁定。当前以配置1.1选择输入、任务、预算、数据范围和资源策略；旧文中的固定案例限制及统一8 GiB公式不再是当前行为，详见[通用性与资源口径修正](formation-controller-generality.md)。

正式运行前另见[四项补查](formation-pre-run-review.md)：有效配置子集摘要、三类来源核验、真实进程测试及磁盘启动门槛已补入。该次运行改用D盘全新输出目录，通过原配置磁盘门槛，没有降低资源预留或修改正式输入。

## 使用

在项目根目录使用项目虚拟环境。配置中的 `run_directory` 可设为 `generated/` 下的全新目录，或外部磁盘的绝对路径（例如 `D:/formation-runs/new-run`）。相对路径仍限制在项目 `generated/` 内；禁止使用磁盘根目录、项目祖先目录或项目源码目录。保留正式输入不动，磁盘预留按实际输出盘检查，锁、阶段修订和发布清单均跟随输出目录。

```powershell
# 只读：schema、任务集合、真实知识文件、环境及预算预检，不启动HermiT
.\.venv\Scripts\python.exe -B -m workflow_tools.run_formation_analysis --config docs/task-flow/formation-controller.example.json --check

# 真实运行命令；本次开发没有执行此命令
.\.venv\Scripts\python.exe -B -m workflow_tools.run_formation_analysis --config docs/task-flow/formation-controller.example.json

# 同一运行的显式恢复；不复制历史实验结果
.\.venv\Scripts\python.exe -B -m workflow_tools.run_formation_analysis --config docs/task-flow/formation-controller.example.json --resume
```

当前适配器支持单成员主用评分、已有多容量原生输入和任务内R→D→A固定SE协议；任务名称/数量、输入、本体、原生候选上限及联合预算不锁定到15任务案例。候选上限须与给定原生输入一致，联合预算独立作用于搜索副本。不同数据范围必须匹配其已批准规则；不承诺任意SE机制、任意DAG或原始资料转换。

首次运行保留各任务完整原生输出、评分池、联合导出和ZIP来源包，因此磁盘需求会大于历史经过人工收尾的包。没有自动清理功能。

原生构造/核验的局部索引优化和永久计时见[性能与计时报告](formation-native-performance.md)。原生输出新增 `timing.json`；总控每次调用单独保留 `timing-<UUID>.json`，最终Run清单记录完整阶段计时，中文报告展示截至报告生成前的分组计时。恢复复用与实际执行分别统计，旧正式运行不补写计时。

联合资源检查可选配置：`joint_resource_check`为`stateless`（缺省）或`incremental_v1`。后者只替换分支定界的前缀资源检查实现，不增加剪枝，搜索后原检查和独立容量重建仍执行；穷举模式明确回退原实现。`search_config.json`记录选择，`resource_check_diagnostics.json`单独保留增量准备/检查/回滚计时及工作量，均跟随联合阶段发布绑定。配置有效摘要接入joint消费边界，正式示例不自动启用。实现和局部实测见[增量检查验收](../../优化时间/增量前缀资源检查实施与验收-20261213.md)；该实现已完成上述新的正式15任务全流程，研究警告与未证明最优边界继续保留。

## 评分阶段核验承接

总控评分命令启用 `--reuse-native-verification`。仅在同一Run的 `commit.json` 仍指向该原生修订，且发布摘要、验收身份、原生报告及完整推理证据均匹配时，尝试承接原生阶段已经独立完成的真实OWL推理和规划回放。重新核对实际输入及知识文件字节摘要、全部原生代码依赖和环境身份（含Java、HermiT JAR及依赖包版本）；首版要求严格一致，不推测版本兼容性。

缺少已提交验收或依赖/核验契约变化时回退到完整核验；发布物篡改、候选与发布报告不一致时阻断。评分仍独立核对指标、完整候选池的归一化上下文、分数、所选网络及其容量可行性。`source_binding.json` 的 `native_verification_handoff` 逐次记录承接或重核验方式；承接时 `fresh_owl_verification=false`，表示评分阶段没有再次运行OWL，不否认原生阶段的真实核验。

独立评分CLI和现有调用者默认保持完整重核验。失败恢复仍由阶段修订机制处理，不承接未提交阶段，不跨Run使用核验缓存。来源包及FDNA消费者的既有核验不变；不承诺消除全流程所有重复工作或某个固定提速比例。

验证包括合成发布/恢复/篡改测试，以及历史合成候选的真实HermiT完整核验与新建临时发布承接对照；不将这些验证称为优化后正式15任务全流程验收。对照必须保持指标、归一化结果、选择网络和独立评分核验结果一致。

## 实际接口

| 阶段 | 生产及消费接口 | 验收边界 |
| --- | --- | --- |
| 预检 | `run_formation_analysis.preflight` | 输入/schema、每任务映射、本体快照、环境、预算；尚未推理 |
| 每任务原生 | `team_feasibility.main → run_teams → SearchSession → compile_tuple → knowledge_context → reason_scene → infer_owl` | 原入口实际HermiT与`team_verify`，不拆分虚构的推理缓存 |
| 每任务评分 | `formation_native.score → run_team_optimization → raw_metrics/freeze_and_score → verify_team_optimization` | 保留原评分公式、完整冻结归一化上下文与指标；独立参考枚举仅限1组合，不宣称证明最优 |
| 联合选网 | `formation_native.joint → joint_network.optimize/network` | 合并任务上下文与无冲突链路，资源/容量政策必须一致；由实际所选步骤和通信重新构造容量，与生产结果比较 |
| 来源打包 | `formation_native.package → formation_source.load_bundle/capacity_binding` | 正式index/joint/hash/storage/publication结构；归档原生推理输入、结论及报告，CRC/条目摘要核对；不继承历史passed |
| 能力事实 | `formation_source.main → extract_facts/candidate_graph → formation_source_verify.verify_projection` | 完整任务/能力/物理身份/路径，未批准候选图 |
| 任务结构 | `formation_rules.instantiate → formation_task_outputs.compile_review` | 版本化规则批准引用＋当前事实绑定；旧1.0整投影审查保持原校验 |
| SE | `formation_simulation.main`＋`formation_acceptance.audit_samples` | 固定生成协议、成组划分；确定性回放和独立展开单父标量公式；RNG和身份原语共享 |
| 拟合输入 | `formation_fit_inputs.prepare` | 从本次拓扑/样本生成protocol和两模型配置，固定顺序与δ边界，不读取拟合结果 |
| 拟合发布 | `run_formation_fdna_fits.main/finalize_publication` | 实际双模型、每环境/接收节点完整性、预测标量审计、诊断、归档逻辑清单；自动根publication_manifest |
| 扫描 | `formation_dependency_sweep.main`＋`formation_acceptance.audit_sweep` | 原扫描/绘图整体调用；全网格标量结果、覆盖标记及模型/环境/节点覆盖核对，不只检查0/50/100点 |
| 报告 | `render_formation_dependency_examples`＋`final_report` | 当前所选装备标签、动态数值范围、误差表、任务内增益、图件索引及阶段证据；不修改已发布扫描目录 |

来源包的内部 `integrity_report.json`明确标为等待当前消费者重核验；外层 `source_acceptance.json`记录本次实际`load_bundle`及容量重建通过。后续消费者仍实际重核验，不凭历史字段通过。

## 发布及恢复

若配置含N个任务目录，则有2N+10个必需阶段：预检、N对原生/评分、联合选网、来源包、事实、结构、SE、拟合输入、拟合发布、扫描、报告。当前15任务示例为40阶段。

`formation_runtime`采用同Run串行修订；产物写`stages/<stage>/rNNNN/`，不移动带绝对来源引用的目录。阶段完成先输出验收及排除自身的白名单发布清单，再原子替换唯一权威`commit.json`。工作区内存在文件、甚至已经有清单，但没有权威提交记录，都不是有效缓存。失败保留旧修订、日志、临时记录与失败信息。

恢复核对当前实际文件字节SHA-256、代码、配置、环境、父修订、验收版本、必需输出及ZIP条目。变更使对应阶段及后继退出活动提交；无关文档不属于代码依赖。原生阶段直接绑定各自输入，预检配置快照不作为其数据父产物，避免仅改变拟合设置就使原生成链失效。FDNA阶段的代码依赖采用保守模块集合，尚未承诺全部细粒度缓存。

各阶段签名还保存实际有效配置子集及其具名摘要。原生、评分等需要真实推理的CLI现在由Windows Job Object监管，确保整个后代进程树退出后才释放正常写者身份；状态不确定仍阻断，不自动抢锁。来源三类核验在最终报告中分别列出，不把包内pending当作passed。

所有输入与父发布在提交及最终Run汇总时再核对。Run最终汇总另行原子提交，分别输出运行完整性与研究结论；图文阶段完成不能覆盖先前失败。没有完成全部40阶段就没有Run完整成功提交。

本机OS独占锁记录主机、PID、Windows进程创建时间及随机持有标识。正常错误返回后可显式恢复；崩溃、强制终止或中断后，旧所有者/子进程状态不确定时阻断，不自动按超时/PID猜测接管。**当前没有自动崩溃锁接管工具**；需先检查进程和证据，再单独实施受控恢复。测试不等于已经支持所有进程树恢复场景。

摘要是具名文件字节摘要，不声称实现`formation-controller-canonical-v1`，不改容量既有摘要。不提供跨Run复用、核验器升级的verification_only迁移、网络盘、多写者调度或权限隔离。可信边界为用户本人本机环境；SHA-256不认证审批者身份。

## 警告和研究边界

配置枚举本轮可放行的具名警告。未知警告、容量失败、缺模型/环境、缺来源证据不能发布。保留有界搜索未证最优、基础式表达误差、参数不可辨识/触边/多起点差异、边际覆盖及δ外推诊断。负值若出现在标记支持内会阻断；已声明范围的外推负值保留，不裁剪。

规则文件登记用户已重申的模拟口径，没有自动批准接口；新增能力URI、任务、活动、供需方向或指标语义需要新批准记录。旧review仍只适用于原投影；新的2.0封装通过严格重新实例化比较绑定当前事实，未删除旧摘要检查。

## 本次核对与未核实部分

已沿主要入口核对输入契约、规划/映射、真实推理桥、执行/通信、评分、联合搜索、容量生产与参考实现、来源/投影、审批/结构、SE生成、拟合、扫描及图文调用。读取了对应formation测试以及容量/联合搜索测试、正式任务清单、必要输入样本、历史index/storage/publication与验收摘要。

没有逐行通读全部间接模块和schema，没有逐一展开历史候选，没有重新验证历史五个完整包，也没有进行本轮正式15任务生成/拟合/报告全流程。实际新运行的磁盘、长时推理和Windows异常中断场景仍待验收，不能据静态核对或合成测试声称全部生产边界已通过。

测试入口：

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_formation_pre_run tests.test_formation_controller tests.test_formation_controller_integration tests.test_formation_source tests.test_formation_task_outputs tests.test_formation_simulation tests.test_formation_fit_review tests.test_formation_dependency_sweep tests.test_capacity_canonical tests.test_capacity_ledger tests.test_capacity_execution tests.test_joint_network
```

新测试覆盖临时合成双模型拟合/发布/扫描、全网格篡改、模型缺组、任务路径合并、多容量选网、规则范围、摘要篡改、部分写入、原子提交失败、失败恢复和未知警告。它们不生成正式候选，不伪造新的OWL验收，也不是正式全流程验收。

首版实现时执行记录：原11模块共155项通过；只读正式预检覆盖15任务、92个输入/知识文件。临时合成集成使用1个R/D/A任务、双模型及3环境，共1818扫描点，并实际导出中文PNG/PDF和含误差/增益表的Markdown报告；没有执行正式15任务的27270点新验收。系统默认Python缺少jsonschema，验证使用项目`.venv`。

四项补查增加`tests.test_formation_pre_run`。其真实测试进程只覆盖控制和互斥语义，不作为新的OWL或正式任务运行证据。使用`--check`需同时查看输入验证和启动准备状态；当前磁盘余量低于8 GiB门槛。
