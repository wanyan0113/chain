# 装备层资源引用集成（1.2）

`flat-native-task-input-1.2`沿用1.1的装备能力推理、任务活动指标和通信输入。统一CLI与HTTP入口均识别该版本。当前操作仍为`preview`和逐任务`chains`，不将逐任务可行性解释为联合网可行性。

## 资源组

`scene.resource_groups`每项为：

```json
{
  "id": "shared-subset",
  "capacity": 1,
  "members": [
    {"physical_id": "equipment-x", "scope": "manifestation"},
    {"physical_id": "equipment-x", "scope": "forwarding"}
  ]
}
```

`physical_id`为原装备身份；`scope`为已证明活动成员的规范角色，或明确通信服务规则声明的范围。省略scope表示该装备的全部已生成成员；明确scope只选对应功能，不能将部分成员共享组扩大成整机共享组。组内选择器重叠、无匹配、未知装备和重复组身份均拒绝。输出仍为原生`artifacts`成员列表，不修改组身份或容量。

## 多容量模型

`scene.policies.multi_role_capacity`沿用原模型，但输入省略`role_codes`。系统将已证明的insight、coordination、manifestation活动成员分别登记为R、D、A，将已证明通信服务登记为C。C的原生容器虽为coordination，不能因此赋予D占用角色或Decide能力。

`resources`、`rules`、`format_version`、`occupancy_policy`逐项保留，包括资源身份、归属、单位、额度、规则角色、冷却与策略版本。适配器不增补缺失资源、不合并独立资源、不修改容量公式。完整成员及服务装配后才执行原生政策校验；内部活动场景脚手架不执行规划，也不作为已核验完整产物返回。

本协议集成的是既有`communication-endpoints-v1`原生资源模型，不新增接口级或任意子资源记账模型。通信接口若携带独立`resource_id`，统一原生入口仍明确拒绝，不能将仅有来源记录说成额度已核算。底层通信投影API仍可保留该来源字段。

## 任务上下文

`scene.contexts[].artifact`在1.2中使用上述装备选择器，而非成员编号。其余字段沿用原生上下文结构。例如同一装备的决策与执行上下文不同，可分别限定coordination、manifestation，不能将两份数据按装备覆盖合并。

任务身份和装备身份必须存在；输出出现重复任务/成员上下文时，原生校验拒绝。已知装备或功能尚无已证明成员的上下文不生成角色，原记录保留在输入快照，并在独立核验`resources[].not_applicable_contexts`中逐项报告。

## 核验与兼容

部分历史业务规则仍读取`artifact.source_role`。当且仅当该字段确被规则引用，1.2在OWL能力证明及成员生成完成后，为活动成员派生R/D/A兼容值，并由独立核验器重新核对。它不是能力推理输入；1.2禁止装备属性或属性投影预填/覆盖source_role。通信服务仍不被当作D。没有引用该字段的案例不额外增加它，以保持原有输入及候选身份。

`equipment_resources.verify`独立扫描源选择器及输出装备身份，重建组和上下文，并核对全部资源政策。它不调用生产prepare或其成员筛选。能力身份、服务证据、活动指标、通信及原生容量账本继续由各自核验路径检查。

原`flat-native-input-1.0`、任务范围1.0、通信1.1以及直接给成员的入口保持原格式。1.1仍拒绝多容量政策；应显式使用1.2，不能在旧版本下悄悄改变输入含义。指标分配继续使用B1共用核心，未引入第二套指标分配逻辑。

开发案例准备、旧编号回对、文件摘要盘点和选定任务对照均在`workflow_tools`运行，不进入正式逐候选路径。案例准备会读取历史成员进行声明转换，不等于生产适配器依赖旧成员编号。

## 接入既有原生总控

公开的`task_flow.task_scoped_export`接口接受统一入口报告，先独立核验，再将逐任务配置原样序列化成既有jobs/scene/mapping/config/catalog/request目录。它同时保存完整入口报告和绑定记录，供下游输入摘要覆盖；不再次分配指标或更换成员身份。

```powershell
.\.venv\Scripts\python.exe -B -m task_flow.task_scoped_export --report INPUT_REPORT.json --output-dir NEW_NATIVE_INPUTS
```

导出要求新目录和安全、唯一的任务目录名。导出本身不代表联合资源可行或FDNA验收；这些仍由既有消费者、明确的实验规则及其独立核验完成。
