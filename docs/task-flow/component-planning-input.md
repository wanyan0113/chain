# 装备公共属性与功能组件输入

> 历史记录：在明确功能字段的扁平输入完成三方对照后，本页对应的组件入口已移除，原实现和测试已归档。当前入口及试用方法见 [扁平装备输入](qualified-flat-equipment-input.md)，不要再按下文组件格式调用当前API。

## 用途与入口

新增 `equipment_components` 输入方式。用户提供装备公共属性、各功能组件自己的属性和运行条件，不预填侦察、决策或执行角色。每个组件单独作为本体推理主体，按已声明的事实映射与本体条件得到能力，再生成规划角色候选。同一装备的多个组件仍共享该装备登记的物理资源。

旧 `equipment_only` 扁平装备输入和 `equipment_members` 已划分成员输入继续保留，未删除旧数据、迁移入口或历史证据。

后续新增原生组件协议 `component-native-input-1.0`，保留主备用及组件级通信配置；它与本页首版平台直连协议有不同的输入结构，不混用默认规则。三任务十五装备属性推理对照与试用说明见 [专门记录](fifteen-component-property-comparison-20261214.md)。

网页通过 `python -m excel_entry.weekly_app --port 8878` 启动，访问 `http://127.0.0.1:8878/physical-input`，选择“装备公共属性与功能组件，推理生成成员”，加载示例。支持预览、构链和评分选网。示例是开发用模拟案例，其布尔属性不是实测能力证明。

命令行沿用：

```powershell
.\.venv\Scripts\python.exe -B -m task_flow.planning_input --input 输入.json --output-dir 全新输出目录
```

外层请求为：

```json
{
  "format_version": "planning-input-1.0",
  "input_mode": "equipment_components",
  "operation": "optimization",
  "data": {
    "format_version": "component-planning-input-1.0",
    "chain_input": {},
    "quality_policy": {},
    "weights": {"time": 0.3, "accuracy": 0.4, "cost": 0.3},
    "max_network_nodes": 1000,
    "max_reference_combinations": 1000
  }
}
```

上面的空对象仅说明结构，不是可执行输入；网页提供完整可执行示例。`chain_input` 沿用现有规划、活动映射、配置、业务规则、任务起点和通信声明结构，其 `physical_input.format_version` 改为 `component-equipment-input-1.0`。

## 属性与身份

`physical_input.equipment[]` 的结构如下，其他任务与知识配置沿用现有约定：

```json
{
  "id": "platform-X",
  "attributes": {"platform_height": {"value": 1000, "unit": "sim-height"}},
  "available": true,
  "capacity": 1,
  "consumable": false,
  "inventory": 0,
  "cooldown_s": 0,
  "source_refs": ["explicit-simulation"],
  "blocking_issue_ids": [],
  "components": [
    {
      "id": "platform-X-sensor",
      "attributes": {"sensor_range": {"value": 80, "unit": "sim-distance"}},
      "available": true,
      "source_refs": ["explicit-simulation"],
      "blocking_issue_ids": []
    }
  ]
}
```

- 装备 `attributes` 是显式公共属性，供其每个组件使用；组件 `attributes` 只供本组件使用。两层同名字段报错，不静默覆盖。
- 不再依赖旧案例的字段名分组表来猜归属，归属由新输入的嵌套结构明确表达。字段到本体属性的类型、单位映射仍由所选知识文件定义。
- 装备ID在装备列表中唯一，组件ID在本次输入内全局唯一。相同装备可以有多个同类组件，各自保留身份、指标和候选ID，不按角色合并。
- 组件可选提供已声明的非角色本体类型；不能提供 `role`，也不能预先断言规划角色类型。公共或组件属性不能藏入身份、角色及适配器保留字段。
- 组件是否可用同时受自身与所属装备的状态约束；阻塞记录合并，不能以组件启用绕过装备禁用。
- 活动指标表 `config.execution.member_metrics[].artifact` 引用组件ID；指标名称与活动依旧按原规则匹配。缺少适用指标会阻断，不编造性能数值。

## 通信、资源与核验

`physical_links` 引用物理装备ID，表示调用者显式批准的平台通信关系，适配到两端组件的角色候选。跨组件内部交接也必须显式登记平台到自身的关系与时延。首版仅沿用自动装备入口的显式直连协议，不新增中继自动适配，不借用旧角色通信权限。

容量、库存、消耗及冷却目前统一在装备层声明。本轮不新增组件专属容量模型。编译阶段在进入任何原生候选构造前，将候选的 `physical_id` 绑定到真实装备，并另外记录 `source_component_id`。因此通信同UID参与者去重、装备总容量与共享库存继续由既有原生规则处理。

`candidate_report` 是复用现有推理器产生的组件主体规范化证据，其中内部主体ID是组件ID，不能将其内部临时“equipment”列表理解为真实装备列表。报告额外保存 `component_to_physical`、角色到组件与物理装备的映射，以及该证据范围说明。公开成员表同时展示组件来源与装备归属。

核验重新执行组件OWL推理，核对输入与编译绑定，继续执行原生成链核验、独立物理资源扫描、评分及选网核验。没有复用历史通过标记，不在新输入中复制生产候选的通过结论。

## 验证边界

新增开发测试覆盖公共属性与组件属性隔离、同装备多个同类组件、独立指标、共享容量和库存冲突、字段覆盖与重复ID、角色预断言、缺失指标阻断、归属篡改、外层模式选择及真实数值映射与HermiT推理。数值测试使用临时知识目录和改名平台，未改动正式知识文件。

本轮未执行正式15任务全流程，未将正式输入迁移到组件格式，也未证明任意本体、任意通信协议或任意多层组件结构均可自动适配。没有性能提速结论，未修改评分和FDNA公式。

## 2026年12月14日检查记录

- 改动前直接读取GitHub分支：`codex/task-flow-planning` 的远程提交与本地HEAD同为 `2cae18ddc92316cd423d6db981c1f769f3b999b7`。
- 改动前四组原入口测试46项通过；新增入口与旧双入口回归共19项通过；补充网页POST检查后，组件入口11项测试全部通过。不同轮次有重复项目，不能相加当成独立测试数量。
- JavaScript语法检查通过；本地页面与组件示例接口HTTP状态均为200；测试中的组件预览POST也为200并返回核验通过。
- 命令行从 `tmp/component-entry-trial-20261214/input.json` 运行至全新 `output/`，得到16条候选链、4组资源可行组合、选中网分数0.5，独立参考完整检查64种组合，结果一致。此为模拟小案例，不能当成正式15任务验收或实测装备能力验证。
- 原始工作区中的schema换行状态、既有文档删除与其他未跟踪文件未清理；本轮新增实现尚未提交或推送。
