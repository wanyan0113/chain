# 通用成员耗时与中继路径配置

此扩展由现有 `task_flow.team_feasibility` 和 `task_flow.team_optimization` 入口消费，没有新增运行入口。公共模块是 `task_flow/team_execution.py`，不读取案例目录，不识别具体实体编号、背景名称或原始数据生成器的字段。不同背景通过同一套 jobs、scene、mapping、config 和评价注册表输入。

本页的组级质量说明针对既有能力互补组织方式。[正常主用与静态备用模式](normal-primary-standby.md)每环节只启用一个对象，复用本页的可选时间/中继能力，但直接读取单对象精度，不要求额外手填团队质量。

## 哪些能力可以复用

| 能力 | 公共实现与数据边界 |
|---|---|
| 多环节规划 | 沿用活动前置条件、效果和目标规划；本扩展不固定环节数 |
| 同环节多成员 | 沿用既有能力互补组装和逐能力分工，目前最多2个成员；不为凑成员数捏造能力 |
| 候选级时间 | 按实际成员耗时和融合耗时计算，可容纳同任务不同长度的候选流程 |
| 中继通信 | 从输入声明的路径目录选择备选；区分直接控制关系和通信路径 |
| 资源占用 | 真实成员、通信端点和中继均计容量、库存、冷却；沿用scene.resource_groups表达共享物理实体 |
| 团队评分 | 预填声明的成员和融合指标，组级质量仍由外部明确输入，跨流程统一归一化后联合选网 |
| 验证 | 流程重放、OWL证据核对、独立时间/占用重建、指标复算及有界穷举最优值对照 |

任务规则、能力URI、本体知识、设备性能、成本、质量、连通关系和评价假设都是输入数据，不是公共模块里的案例分支。

## 启用方式

原有 `config` 增加可选 `execution` 字段，同时把 `internal_policy` 设置为 `member_to_hub_routes`，`schedules` 设为空对象。具体Schema见 `task_flow/team_execution.schema.json`。未增加该字段时，原直接连接、固定区间、1.1评价契约保持原路径。

下面是配置形状示意，正式输入须补齐所有实际候选会用到的成员和融合记录：

```json
{
  "format_version": "team-execution-1.0",
  "timing_policy": "serial_member_timed",
  "allow_adjacent_reuse": false,
  "member_metrics": [
    {
      "artifact": "sensor-a",
      "activity": "observe",
      "duration_s": 2.5,
      "cost": {"value": 1, "unit": "credit/use"},
      "source_refs": ["synthetic-example"]
    }
  ],
  "fusion_metrics": [
    {
      "activity": "observe",
      "duration_s": 0,
      "cost": {"value": 0, "unit": "credit/use"},
      "source_refs": ["synthetic-example"]
    }
  ],
  "relay_metrics": [
    {
      "artifact": "relay-a",
      "duration_s": 0.1,
      "cost": {"value": 0.2, "unit": "credit/use"},
      "source_refs": ["synthetic-example"]
    }
  ],
  "routing": {
    "closed_world": false,
    "direct_latency_s": 0.01,
    "routes": [
      {
        "from": "sensor-a",
        "to": "coordinator-a",
        "paths": [
          {"via": ["relay-a"], "source_refs": ["synthetic-example"]}
        ]
      }
    ]
  },
  "source_refs": ["synthetic-example"]
}
```

成员和融合指标使用 observe/decide/act/assess 活动键。若两个同角色活动指标不同，可加 `capabilities` 列表，精确匹配环节需求能力集合；精确记录优先于该活动的通用记录。重复、缺失或含糊的记录会拒绝，不丢弃缺指标的候选来伪造最优。

路径目录声明完整可用路径，`via` 是按顺序经过的资源编号，均须存在于scene.artifacts并有中继指标；不会根据节点名字或坐标自动造边。多条path作为独立选路候选，路径身份纳入候选哈希。无中继的显式直接/本地路径须填写 `latency_s`；含中继的路径不能另填该字段，时延为各中继声明时延之和。直接scene.links也可沿用，但不会把中继可达性写成直接OWL通信事实。

`closed_world:false`时，缺路径保留unknown并阻止完整性证明；只有明确声明目录完备，缺失才当作不连通。控制关系始终按输入的有向 `controls` 核验，反向通信或中继可达不构成反向控制。不可用中继排除相应路径；必需事实未知则保留未解决状态。

## 时间和资源语义

对每个候选，任务开始时刻取scene.tasks.start_s，不搜索开始时刻。先按既有控制/交接规则串行传输，再进行组内成员到hub的传输，重复端点对合并为一次消息，最后执行当前环节。环节时长为成员最大耗时加显式融合耗时，所有成员保守占用整个环节区间。各节点库存按实际执行次数计，端点发消息不重复消耗其活动库存，中继按消息计其声明库存。

事件使用精确整数毫秒构造，再输出秒数；不接受更细时间或非有限值。所有占用使用 `[start,end)` 并计各自冷却；同一时刻释放后可重新占用。中继与端点若属于同一个容量受限资源组，也会产生实际冲突，不能免费复用。

这是固定串行时序政策，不是自动排程优化：不自动插入等待，不搜索消息顺序或并行活动DAG。相邻复用需要显式允许，并仍受mapping中的复用政策和实际冷却/库存约束。搜索受原有chain_nodes和chains_per_task预算限制，触限会报告覆盖不完整。

## 评分和原入口

入口顺序不变：

```powershell
python -m task_flow.team_feasibility --jobs <jobs.json> --scene <scene.json> --mapping <mapping.json> --config <config.json> --output-dir <新输出目录>
python -m task_flow.team_optimization --source-report <team_report.json> --output-dir <指标目录>
# 补全注册表中的组级质量、语义、适用条件及来源后：
python -m task_flow.team_optimization --source-report <team_report.json> --metrics <metrics-to-fill.json> --output-dir <新优化目录>
```

新时间政策生成评价契约1.2与优化报告1.2。注册表的成员和融合指标来自绑定配置，不能在评分阶段改耗时/成本而不重新生成执行区间；外部仍须提供逐方案组级质量。没有默认质量，不从成员精度或能力值自动相乘/取最小值，不把质量分数解释为成功概率。

该政策的链级耗时包含显式通信时延，成本包括活动与逐消息中继成本；质量只连乘外部声明的环节组级质量，中继没有被擅自赋予成功率。网络目标仍是所选链评分平均值，资源约束为硬约束。“候选集最优”限定在已生成并冻结的候选集合与声明政策内，不等于所有流程、路径和调度的全局最优。搜索或独立参考触限时保留未证明状态。

## 验证范围

`tests/test_team_execution.py`使用通用小型合成数据，并通过原有入口测试动态时间和评分。真实推理边界在集成测试中替换为已有合成证据，以免启动Java；这不构成真实OWL推理验收。测试包含不同名称背景、三/四环节比较、多成员、中继备选/多跳、共享资源、库存、冷却、unknown、篡改检测和旧配置回归。时间/资源验证不调用生产端的区间构造器；网络结果还与有界穷举对照。

此改动没有修改十五实体案例数据，没有为其导出正式输入，也没有运行该实际案例。
