# S2-V4：双模式共同源码 · 本地冻结候选

**范围只含共同源码、三项固定依赖和输入契约。** 本地候选分支 candidate/s2-v4-common-review 以 6448da9923d1ab0ab7727781341085d4b21630d2 为父。没有正式合并、推送、验证器默认切换、正式十五任务调度、波动线取样或生产提速结论。开发、生产使用同一份源码。总控未指定 mode 仍按 development 执行完整检查。

## 审查谱系

起点为父提交下 review/S2-V4 的评审清单及其验证工具，2542 份源码和原有跟踪项逐项复核。保留 1.1 共同适配（fdna/formation_rules.py），主备白名单及结构实现、生成/独立核验、业务公式、容量约束、冷却、拟合、预算及阶段发布流程。

发现原评审总控以源码树为规则边界，旧版生产策略遇到版本漂移可以回退。因此，原始评审副本不能直接用作本次冻结身份。**以下 5 项是新增冻结约束与其接入点**，相对已审 2542 项有 3 处调整、2 处新增。共同业务代码和审批事实保持一致，补充后的 2544 项身份另行记录。此前三任务的证据按各自源码与策略身份解释。

- task_flow/freeze_approval.py
- task_flow/frozen_inputs.json
- task_flow/registry_policy.py
- workflow_tools/formation_runtime.py
- workflow_tools/run_formation_analysis.py

## 外部字节绑定

本地规则原件不随源码分发，不写入 Git 历史。本机权威副本的唯一准入位置和身份如下。

- 绝对位置：D:/formation-approved-inputs/S2-V4/219d0e145f149979fa368c6082154aaf56835bd910501de9e907d3f8ee1ccda4/formation-output-rules-v1.json
- 原始字节 SHA-256：219d0e145f149979fa368c6082154aaf56835bd910501de9e907d3f8ee1ccda4。不使用 JSON 重排、重新编码、换行处理或文件时间作等价判断。
- 审批来源：{"approval_status": "approved_assumption", "approval_date": "2026-12-13", "approval_sources": ["user_request_2026-12-13_confirmed_experiment_scope", "formation_generator/selected_60_aircraft/fdna_inputs/task_outputs_v1/review_approved.json"]}。历史两份已交付 Run 经权威指针和阶段清单回查，摘要与本机原始规则一致。具体来源、适用声明与包版本见 task_flow/frozen_inputs.json。该审批只用于对应案例。本候选没有代替原审批人授权其他案例。
- 使用旧配置的逻辑位置或合同规定的外部绝对位置时，受约束案例都只读该原件。源码中的历史 1.0 文件保留原评审字节，不能代替批准副本。其他案例沿原适用边界核验。开发和生产锁定同一身份。
- 总控依据固定契约校验实际字节和依赖；绑定进入声明、真实预检和阶段输入。受管评分工作进程读取同 Run 记录并重建策略，在生成和独立核验入口各核对。阶段入口、提交及终验会复查，恢复先对照历史身份。不对采样点间已还原的瞬时修改作保证。绝对路径或批准版本变化必须重新评审，不能通过改配置绕过。

## 复现交接

1. 在独立完整克隆中检出本候选提交，使用匹配的 Python 环境，运行 python -B review/S2-V4-freeze/verify_package.py。工具从 Git 对象逐项还原并比对。Windows 命令示例：

~~~powershell
python -B review/S2-V4-freeze/verify_package.py --export ../S2-V4-common-copy
Set-Location ../S2-V4-common-copy
New-Item -ItemType Directory -Force -Path tmp
~~~

2. 目标必须是仓库外的新目录。原始换行按清单恢复。tmp 为测试夹具，不属于源码清单。外部规则须按契约独立配置；原始数据、Run、试验副本及日志不作为候选改动收录。任一检查失败，不使用该导出作验收。复核命令需在本地实际审批原件可访问的环境执行。
3. 候选要求及本次读取的实际版本均为 {"jsonschema": "4.26.0", "referencing": "0.37.0", "jsonschema-specifications": "2025.9.1"}。预检与恢复重新核实，不复用历史环境观察值。不符合版本锁时本地候选拒绝，不把正式允许的旧验证器业务回退视为本候选环境合格。历史身份不得回填或沿用。
4. 两模式的交接证据为 candidate.json 中 identities。共同源码原始文件清单标识 2e5a947fa1fee0ce7e9d6a200811553ee2fef04c3f644005260556bd56cccb67。属于可复现性信息，不是数字签名、真实性背书或实验结果。

## 本次证据边界

85 项回归通过。获批三任务的正式小副本分别跑通两模式、16 个阶段、最终清单与同身份恢复，32 项核对一致或对应各自合法来源，均保留 13 条警告。另用测试副本和独立合同核验三任务外部读入及恢复拦截，身份不同，不混为正式十五任务验收。十五任务仅做存量权威记录及离线身份校验（18 项拒绝）。未运行十五任务模型推理、正式预检或性能实验。

需要正式性能批准后，先核对可用磁盘、真实输入、审批及代码环境余量；至少三次同配置、同盘无采集清洁基线后才做两轮交错的四个全新 Run。逐一检查实际路由、上游身份和最终交付。保留默认开发入口，生产启用与合并另议。