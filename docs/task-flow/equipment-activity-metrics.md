# 装备活动指标分配 B1

本模块只分配输入已提供的活动指标，不推理能力、不推导性能数值、不配置通信或资源。成员绑定必须由调用方先完成独立能力核验，不能用本模块的成功结果代替能力证明。

## 调用边界

`task_flow.equipment_activity_metrics.prepare`接收装备身份、已证明的成员绑定、任务身份、成本单位及指标输入，产出每个任务的成员级`member_metrics`。

`task_flow.equipment_activity_metrics_verify.verify_projection`从原始行和成员绑定独立扫描重建分配结果，不调用生成侧prepare或其选择器实现。两侧共用基础schema格式校验、稳定摘要和已有活动角色定义，不共用分配结果。

## 输入例子

```json
{
  "format_version": "equipment-activity-metrics-1.0",
  "source_refs": ["declared-example"],
  "member_metrics": [
    {
      "artifact": "equipment-x",
      "activity": "decide",
      "duration_s": 2,
      "accuracy": 0.9,
      "cost": {"value": 3, "unit": "u"},
      "source_refs": ["declared-example"]
    },
    {
      "artifact": "equipment-x",
      "activity": "decide",
      "task_id": "task-b",
      "duration_s": 4,
      "accuracy": 0.85,
      "cost": {"value": 5, "unit": "u"},
      "source_refs": ["declared-example"]
    }
  ]
}
```

这里artifact是装备身份，无成员编号。task_id为可选的显式任务范围；省略表示全局行。本例数值仅用于说明格式。

```python
from task_flow.equipment_activity_metrics import prepare
from task_flow.equipment_activity_metrics_verify import verify_projection

context = dict(
    equipment_ids=["equipment-x"],
    members={"generated-id": {"physical_id": "equipment-x", "role": "coordination"}},
    task_ids=["task-a", "task-b"],
    cost_unit="u",
)
# members应来自已经独立核验的能力推理，不由输入人员预填角色答案。
projection = prepare(document, **context)
audit = verify_projection(projection, document, **context)
```

## 固定规则

- 规则版本为`direct_activity_task_selector_v1`，只支持现有observe、decide、act、assess及其规范角色定义，不按任务名特判。
- 指标按装备和活动映射到已证明成员，不存在对应成员时报告未适用，不创造能力或成员。
- 选择器为装备、活动及可选capabilities。相同选择器下，当前任务行替代全局行；其他capabilities选择器仍独立保留。
- 原始行的相对顺序保留，不用字典覆盖或额外排序重排输出。
- capabilities精确与默认选择仍交给原`team_execution.metric`。例如任务默认行不会删除另一条全局精确capabilities行；这一行为是版本规则的一部分。
- 同一任务范围内重复选择器、未知装备/任务、角色绑定歧义及成本单位冲突直接报错。跨不同任务的同一选择器合法。
- 数值、成本单位及source_refs直接复制，不做单位换算或估算；duration_s表示秒，accuracy沿用现有定义。
- 输出移除task_id并写入生成成员ID，可用作该任务的旧执行指标行；每任务输出互相隔离。
- 结果绑定输入、成员、装备、任务和成本单位，保存输入行到目标行的追溯。改输入或规则后不能沿用旧核验结果。
- 没有声明的指标不补默认值。这里只验证已提供行的分配；必需阶段缺失仍按原下游查找和输入政策处理，空输出不代表任务可规划。

## 与既有入口的关系

既有`flat-native-input-1.0`装备指标关联逻辑和公开格式保持不变。其verify新增独立业务分配检查，从已核验OWL事实和原始字段核对成员、属性和活动指标，不调用旧编译器生成期望值，也不另跑一轮HermiT。

新增带task_id的分配API独立可用；尚未把它加入统一JSON入口的新格式，也未将多任务不同指标塞入原来的共享config。这类完整消费属于C集成，须与B2的中继及资源身份适配衔接。不要把分配API输出直接当作已验收的十五任务规划输入。

## 开发对照

`workflow_tools.check_equipment_metric_cases`使用两个冻结准备案例，先独立重放OWL，再按装备/活动分配，最后才读取旧成员答案核对原值、单位、来源及顺序。运行生成物不提交Git。

三任务的19条全局指标按3任务展开为57条；十五任务76个R/D/A成员按任务匹配1140条指标。180条中继指标不属于B1，保持待B2处理。输入和指标具有模拟性质，不是实测性能验证。
