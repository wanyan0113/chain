# 装备通信配置自动适配 B2

## 支持范围

装备或已声明接口的通信端点，根据物理身份与明确功能范围关联到已经证明的成员。允许路由与实际执行路径分开；本模块不推导控制权限，不生成性能数值，不修改物理资源额度，不建立FDNA中继产出状态。

`equipment_communication.prepare`生成原生通信字段；`equipment_communication_verify.verify`从源声明独立扫描重建结果，不调用生产解析器。共享的是格式校验、原有schema与摘要原语，不共享端点分配结果。

## 纯通信输入

输入版本`equipment-communication-1.0`包含source_refs、按上下文顺序列出的tasks，以及可选的interfaces。

每个任务包含task_id、links、routing、relay_metrics，可选local_handoffs和declared_routes_only。这些字段沿用原生名称；from、to、artifact及via中的成员编号改为端点对象：

```json
{"physical_id":"equipment-x","scope":"insight"}
```

scope描述通信适用范围，不证明装备具有该能力；最终只能匹配已经独立核验的成员。scope可省略，但若对应多成员则报歧义。接口已真实登记时可增加interface_id；不登记时不凭空创建硬件接口。

interfaces的每项声明physical_id、interface_id、allowed_scopes及source_refs，可保留已有resource_id。一个接口可供多个已证明成员使用，但每个通信端点必须唯一确定；多个接口均适用时须明确指定。若不同接口映射成同一个原生成员对且无法区分，拒绝合并或覆盖。

纯分配API保留接口resource_id的来源和身份；统一原生构链尚不支持接口独立资源记账时会阻断，不能因为记录了resource_id就声称额度已执行。

## 原生语义保持

- links中的controls、communicates及unknown原样保留，不由路由反推通信或控制事实。
- 路由方向、声明顺序、paths空数组及via顺序均保留；反向查询仍由原edge规则决定。
- paths为空与声明缺失不同；存在空声明时不能回退为直连。
- local_handoffs缺省和显式空数组分别保留，不因同UID自动增加交接许可。
- 中继via必须引用已证明的通信服务，并有本任务的中继指标；时延和成本不由接口参数猜测。
- 新格式拒绝重复、歧义或无法表达的映射；原低层edge的重复端点取最后一条历史行为不变。
- 本模块输出只是允许声明，不是已执行路径或任务可行结论。

## 中继服务证明

`transport_services`依据输入协议明确登记的非通用OWL类及实际分类结果生成通信服务；规则包含id、entailed_type、scope、attribute_fields、source_refs，可选enabled_field。类必须在绑定本体中声明，不接受Artifact等通用类充当服务证据。

规则scope必须与insight/coordination/manifestation活动角色区分；服务在原规划结构中使用coordination容器，但physical_proven_capabilities为空，并保留physical_service_type。不能把该容器标签解释为已经具备Decide能力。

生成服务继续使用原装备的capacity、inventory、consumable、cooldown_s及状态，不按服务数量增加额度。服务身份由物理装备、规则和服务范围确定，不靠C前缀或旧成员编号。纯API的调用者必须先独立核验能力证据；统一入口实际执行这一核验。

规则和属性可以是模拟声明。类型推理通过不构成现实通信性能验证，也不代表任意本体类到通信服务的映射自动获批。

## 统一入口

`planning_input`的equipment_only模式支持`flat-native-task-input-1.1`，操作为preview或chains。它在B1任务范围格式上增加communication和transport_service_rules。

- scene.links必须为空，通信事实只来自communication。
- config.execution省略member_metrics、routing、relay_metrics、local_handoffs、declared_routes_only，避免双份来源。
- B1指标分配继续使用同一核心。B2通信输出按任务写入scene.links及config.execution，服务条目依据OWL证据加入场景。
- 编译器内部的RDA场景准备不用于执行；完整通信声明写入并经独立核验后，原run_teams才消费最终config。
- 旧输入1.0保持兼容。HTTP和CLI走同一个统一入口，通信服务在展示中与决策成员区分。
- 多容量政策中的旧成员引用和接口独立资源记账属于C集成；遇到未完成的资源适配明确阻断，不删除政策、改公式或降低约束。
- 当前仍不支持跨任务联合优化，不将逐任务结果声明为联合网可行。

## 验证口径

三任务原案例以新统一入口实际构链，与B1原生config和144条候选内容一致；没有为原来3个禁用C占位条目赋能力。

十五任务执行通信层对照，覆盖8000条连接、8000条路由、1308条空路径及180条中继指标。未执行正式十五任务新入口全流程。

另用明确增加模拟转发事实的测试场景验证真实OWL、服务生成、统一入口、HTTP、原生中继路径使用及反例阻断；这个扩展测试不冒充原案例已经具备的中继事实。
