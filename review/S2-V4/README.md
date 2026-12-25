# S2-V4 · 双模式共同源码评审包

**用途：供冻结审批前核查。** 当前分支的日常入口保持回退后的完整结构校验。此目录不接入项目包路径，不启动生产策略。这里的 Git 提交只交付审查材料及隔离源码，不能当成已批准的候选冻结提交、正式合并或性能验收。

## 如何取得完整共同源码

在非浅克隆的仓库根目录执行下列命令。只需 Git 和 Python 3.11 及以上。第一条只读核查，第二条可选，导出目的地须在仓库外且尚不存在。

~~~powershell
python -B review/S2-V4/verify_review.py
python -B review/S2-V4/verify_review.py --export ../S2-V4-review-copy
~~~

工具从固定的 Git 基线读取 2,540 个跟踪文件，使用 source 下的 7 份实际源码覆盖 5 处并新增 2 份，恢复隔离环境实际换行。逐个核对共 2,542 个文件的 SHA-256。工具不读取当前工作区业务文件，不会覆盖已有目录。出现摘要差异时停止，丢弃不完整的导出副本。sources.json 记录 Git 树、适配来源、换行表、全部文件及其内容摘要。review.json 提供本轮的证据摘要和判定。归档清单包含基线已有的所有跟踪项。本包没有新增原始数据、Run、实验审批文件或业务产物。还原源码不等于取得案例授权或运行条件。

- 回退提交 `433f6d88e9dd75d40989ef46416d87cd534da9b3`。两组共同使用 `fdna/formation_rules.py`，只从 `23933e9a0a23989258a3a8b1ca19d12ab3abb3f0` 恢复该文件的逐任务能力绑定支持。原有 1.0 角色绑定保留。适配 SHA-256 为 `037d2cb319804bec00ec16ea0af950d4682eb38a5ac1d3a1b706e87870109a5b`。
- 完整文件清单摘要 `f0c492d37f8d2a64e336d4c066fbf6b441c5302ad5fa860ac419315c860a6f19`。它标识本轮隔离源码，不能代替后续冻结审批、运行时原始文件签名或正式提交身份。
- 两种模式使用同一源码。默认 development 走原完整结构校验，production 仅允许已审主备规则命中等价实现。非主备或不符合条件的输入继续走原验证器。回退不产生快路径命中。两者均保留独立业务重建、容量、安全提交、恢复及最终清单检查。

## 审查入口

| 责任 | 隔离源码或由基线还原的路径 |
|---|---|
| 已批准的共同 1.1 适配 | [formation_rules.py](source/fdna/formation_rules.py) |
| 配置、预检、调度、恢复门禁 | [run_formation_analysis.py](source/workflow_tools/run_formation_analysis.py) |
| Run 策略标识、依赖、子进程授权与调用顺序 | [registry_policy.py](source/task_flow/registry_policy.py) |
| 固定规则身份、输入域筛查、独立回退 | [primary_registry_check.py](source/task_flow/primary_registry_check.py) |
| 两次调用的共同注册表入口及业务绑定 | [team_evaluation.py](source/task_flow/team_evaluation.py) |
| 评分生成与独立核验调用、真实评分产物 | [formation_native.py](source/workflow_tools/formation_native.py) |
| 阶段修订、最终门禁与权威指针 | [formation_runtime.py](source/workflow_tools/formation_runtime.py) |
| 原评分生成、全量独立核验、调度、规则实例 | 基线的 task_flow/team_optimization.py、task_flow/team_optimization_verify.py、workflow_tools/formation_pipeline.py 和 task_flow/team_evaluation.primary.schema.json 等，逐项由清单绑定 |

预检、阶段签名和恢复核对 mode、policy、源码、规则及 jsonschema、referencing、jsonschema-specifications 的实际和要求版本。原始文件身份与仅将 CRLF 转为 LF 的快路径资格摘要分开管理。生成、独立核验各读取当前规则、重新检查当前对象。策略不符、未知模式、子进程缺少授权、历史缺少可验证身份均拒绝。历史记录不补填版本。只有最终 commit.json 指向摘要有效的最终清单，且所有阶段及其交接证据一致，才认定有效交付。

## 证据边界与阶段门

复核时重新从磁盘检查了五组三任务内部模拟和单独的故障恢复 Run。正常组覆盖默认、显式开发与生产，以及流水、批次和串行。生产回退组使用隔离环境元数据模拟版本不匹配，没有改动实际安装包。每个正常 Run 都完成 16 阶段，核对 26 条父关系及清单。每组三任务各两次分派。32 项业务对照一致或按本 Run 追溯来源；各组相同的 13 条警告保留。故障注入只在独立测试副本执行，未装入评审源码。两组同身份复用、版本冲突拒绝、落盘但未验收、终验中断、证据损坏及定点重建均按原始指针复核。

85 项回归来自总控、流水、流水状态和评分优化四组。历史实跑的本地证据索引摘要在 review.json。仓库包能独立核对源码，完整实验 Run 和故障日志留在本地。当前证据不能覆盖全部异常输入、断电、跨主机并发和交互终点。三任务分派命中和隔离评分累计计时不能证明十五任务墙钟收益。

| 状态 | 本次 |
|---|---|
| S2-V4 完整源码可还原并核对 | 是，仅供评审 |
| 共同源码候选正式冻结获批 | 待批准 |
| 候选冻结提交 | 未创建 |
| 业务分支合并或生产启用 | 未批准，未执行 |
| 十五任务整链性能验收 | 未启动 |

后续须先取得冻结及运行授权。固定同一候选源码与依赖，核对真实预检、审批、磁盘和环境，再以三次或更多同配置全新无采集运行确定波动线。之后两对全新交错运行，顺序开发→生产、生产→开发。复用、恢复及优化未覆盖样本不得进入优化对照。计时至控制器结束，另验权威提交、落盘报告及业务语义。两对净节省均须超过波动线并有关键路径证据，才考虑收益成立。