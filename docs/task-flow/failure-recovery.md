# 主用—备用第二阶段：故障恢复与方案排序

本文件作为代码实现与核对依据。正常最优网仍由原入口生成；故障恢复以其为基线，另存报告，不修改正常方案。适用于通用背景，不依赖 selected_small_case。暂不处理同环节多成员共同执行、能力互补或工作量分担。

## 主用与备用如何确定

正常网络经过联合评价选出的各环节成员为主用。故障发生后，从原先生成的同流程候选中排除故障资源，联合搜索恢复网络，不仅查看静态备用清单的前几项。

先对可行的整网恢复方案排序，再按每个成员所能支持的最佳恢复网，生成环节备用顺序。环节顺序带有支持它的整网方案 ID；不能把不同恢复方案中的第一名任意拼成新网。备用可以等待其他任务释放，但必须满足连接、资源、库存、冷却、任务依赖及可选截止时间约束。

## 故障与执行状态

- 输入一次明确的资源不可用事件，可同时包含多个故障对象；相同 physical_id 的别名一并失效。
- 已完成环节保留，健康的在途工作继续；故障中的未完成动作中断后重试。若后续交接依赖已失效的上一执行者，则回退到可用交接边界重新规划。
- 成本采用“动作启动即收取全部声明成本”，已失败尝试不退款；重试另计。精度取最终实际执行成员的环节精度，再按链相乘，不将失败尝试的精度重复相乘。
- 切换时间、成本由统一策略声明；更换成员或绕开失败中继时计入。零切换时间表示瞬时切换。
- 未用资源故障或任务全部完成后的故障不改变正常时间线。
- 程序输出计划与仿真切换日志，不发送设备命令，不把计划称为真实切换成功。

## 通用入口

```powershell
python -m task_flow.team_optimization --normal-report normal/team_optimization.json --failure-event failure.json --recovery-policy recovery-policy.json --output-dir recovery-run
```

需要已经选中的 primary_standby 正常报告及 member-timed execution 配置。原固定时间表不自动转成可重排计划；缺少必要执行数据时拒绝恢复。正常入口仍使用 --source-report。

故障输入示例（对象 ID 应替换为实际输入中的 ID）：

```json
{
  "format_version": "failure-event-1.0",
  "event_id": "event-001",
  "kind": "resource_unavailable",
  "observed_at_s": 2.2,
  "failed_artifacts": ["device-A"],
  "source_refs": ["observation-001"]
}
```

恢复策略示例：

```json
{
  "format_version": "failure-recovery-policy-1.0",
  "pending_assignment_policy": "failed_only",
  "in_progress_policy": "retain_healthy_restart_failed",
  "charge_policy": "full_cost_on_start",
  "task_priority": "dependency_then_task_id",
  "switch_time_s": 0.2,
  "switch_cost": {"value": 0.5, "unit": "credit/use"},
  "max_variants_per_task": 1000,
  "max_networks": 10000,
  "max_schedule_checks": 100000,
  "top_k": 5,
  "source_refs": ["declared-recovery-policy"]
}
```

成本单位必须与正常场景一致。可选 weights 指定 time、accuracy、cost，非负且和为 1；否则沿用正常权重。可选 deadlines_s 为任务 ID 到绝对完成时刻（秒）的映射。

failed_only 仅允许替换失效成员，保留其他未执行成员，可调整可用路线；reoptimize_pending 允许联合重选尚未开始的环节。两种模式均保留已承诺的健康在途工作。

## 评价与最优性边界

每个完整恢复方案都重新核算各任务累计时间、精度、成本，包括故障前已经发生的成本、等待和切换开销。同一故障场景内，固定已检查可行整网方案形成的逐任务指标范围，归一化加权后取任务评分均值。按评分降序、恢复耗时升序、累计成本升序及稳定 ID 排序。该评分不能与正常场景的归一化分数直接比较。

调度策略固定为任务依赖优先、任务 ID 顺序、各任务动作顺序不变、最早可行时刻安排。穷尽当前候选与配置时，只声明此候选集及此调度策略下最优；任何搜索预算触限均不声称最优。未找到方案且搜索未完成时返回 undetermined，而非不可恢复。

尚未实现：连续多次故障与维修、自动故障检测、错误结果识别、备用预留策略联合优化、故障概率加权保障最优、所有任务调度顺序的全局搜索。健康在途消息可能在恢复交接时被保守重发，相应耗时与成本计入。

## 输出与核对

- failure_recovery.json：输入绑定、失败范围、全部已检查配置、前 K 个恢复网、环节备选顺序、动作与资源账本、仿真切换日志。
- recovery_summary.md：排序摘要和搜索边界。
- 独立校验重新检查选中动作账本、成本、资源、评分及有界配置回放；不证明本体背景知识正确，也不证明设备执行成功。

合成测试覆盖共享备用等待、健康在途保留、失败成本、截止时间、搜索预算、物理别名、路径故障、无可用备用、无影响故障、报告篡改、两个命名背景及原 CLI。没有运行真实案例或真实设备。
