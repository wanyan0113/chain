# 已验收全流程单页展示

## 按需传播与交互初始化（2026-12-18）

在原六章节单页中，构建时指定`--interactive`可加载已验收拟合模型：05环节按指定节点和SE即时传播，支持小数；展开曲线时才计算当前任务两条101点曲线，并在当前模型快照内缓存。无需重新规划、模拟或拟合。未指定该参数时保留既有扫描结果回放。

```powershell
.\.venv\Scripts\python.exe -B -m workflow_tools.build_formation_presentation --run ACCEPTED_FULL_RUN --workspace INPUT_WORKSPACE --output NEW_PRESENTATION --interactive
.\.venv\Scripts\python.exe -B -m excel_entry.weekly_app --presentation NEW_PRESENTATION --port 8891
```

`ACCEPTED_FULL_RUN`须为包含拟合及正式扫描的已验收运行；生成的展示包、模型及运行数据不随源码提交。服务按摘要校验展示包，模型与Run身份绑定。GET`/presentation/point`计算单点，GET`/presentation/curve`按需生成当前任务曲线；POST仍被阻断。当前显示协议仅支持任务内R/D/A，不把跨任务供需模型默默简化成独立任务行。

总控另支持显式`interactive_query`配置：完整执行已配置任务的规划、模拟及拟合，然后发布`interactive_point`和本范围的最终报告。其Run范围明确为`interactive_initialization_and_one_point`，不执行或声称通过完整扫描；不配置此字段时默认正式全流程保持全部扫描。完整扫描和单点范围不能在同一Run间切换续跑。该范围的模型快照位于点阶段payload中，不直接等同于完整六章节展示包。

单点查询配置字段：`task`（实际任务身份）、`model`（base/free_delta）、`group`（已拟合环境）、`role`（insight/coordination/manifestation）、`se`（0至100有限数值）、`basis`（适用依据）。具体案例值放在实验配置，总控不写死任务数量或名称。

十五任务实测：完整扫描范围702.77秒，保留全部规划/拟合后改为一点范围652.72秒；范围不同且存在波动，不作为全网格算法提速结论。单点本机HTTP中位数约20毫秒；全部27270点对照最大差0。实施、测试、计时及边界见`优化时间/八分钟尝试/按需传播_20261218/实施与使用.md`和`优化时间/八分钟尝试/交互初始化全流程_20261218/实测报告.md`。

以下记录原始回放版本的使用方式与验收结果，历史运行目录可能已清理。

统一服务复用`excel_entry.weekly_app`，显式配置`--presentation`时首页改为六章节单页结果回放，无iframe和多页面跳转。未配置该参数时保留原能力分析页面及原接口。

```powershell
.\.venv\Scripts\python.exe -B -m excel_entry.weekly_app --port 8878 --presentation 'generated/formation-presentation-20261217-v3'
```

浏览 <http://127.0.0.1:8878/>。任务选择贯穿各章节；装备选择联动原始属性、能力证据与活动指标。节点点击高亮共享物理装备，不新增依赖边。候选表按任务延迟加载和分页；传播图读取既有扫描的101个值，模型、环境与SE控件不触发拟合或规划。

展示包由已提交运行的最终权威清单构建。仅允许完整运行且无阻断项；逐项核对读取的阶段发布清单、文件SHA256与长度。装备入口报告根据导出清单核对，并比对实际执行的成员级scene/mapping/config，不能将“记录存在”当作本次核验通过。

```powershell
.\.venv\Scripts\python.exe -B -m workflow_tools.build_formation_presentation --run 'D:/formation-runs/formation-15-equipment-intake-D-20261217' --workspace . --output NEW_PRESENTATION --baseline 'D:/formation-runs/formation-15-controller-20261213' --two 'D:/formation-runs/formation-15-only-two-11f055e-20261214'
```

输出目录必须为新目录。展示命名按物理UID及已证明功能建立别名，侦察机、战斗机、决策中心、通信中继节点，以及预警指挥机、指挥打击平台、察打一体机等均为军事场景展示名，不是新增的本体分类或真实装备型号。计算输入、资源归属、成员ID及结果不改写。

历史时间比较统一采用写锁持有区间，对应44分59秒和28分29秒；本轮新输入总控计时单列，不混作两项优化后的同口径结果。模拟、外推和有界搜索的限制保留；回放不是现场重算。

服务启动时验证展示包全部文件并持有私有字节副本，防止读取过程中混用不同版本。仅提供固定静态资源与展示包白名单；展示模式全部POST返回405，不开放原有计算接口。快照损坏则拒绝启动，查看过程中不写原运行目录。

## 本次验证

- 5项Python测试通过：最终提交及发布文件篡改拒绝、损坏快照拒绝、私有快照隔离、路径白名单、单页HTTP及计算请求阻断。
- 实际十五任务构建：15任务、60装备、88个成员/服务、28383条候选、45个任务产出、39个能力身份、30条依赖、180条R/D对A响应曲线。
- 独立无界面Edge检查：六章节、60装备改名、T5实际中继、候选分页、45节点与共享身份高亮、模型/SE联动、40阶段、历史时间口径、390像素布局；未捕获脚本异常为0，计算POST为0。
- 浏览器截图与核对记录位于本地`generated/formation-presentation-browser-check-final/`，展示数据与截图不混入代码提交。

简短口头提示单独保存在`汇报材料/十五任务单页演示_讲解提示.md`，网页不放长段讲稿。

## 任务属性与传播图补充

任务区从实际request及scene读取开始时间、完成目标、必需活动、初始状态和成员级上下文。匹配关系、边界核对、质量门槛、上下文耗时及环节上限分别保留；可切换联合所选成员或全部76条登记，不将环节约束改称整项任务截止时间。

05主图显示R→D→A三个节点的基准和干预后SE，可选择R或D为起点。R干预的中间D值来自扫描intermediate_outputs，D干预保持R基准，内生节点基准读取实际baseline字段。旧扫描曲线移入折叠区。未增加拟合、插值或新的模型方程，也不裁剪负值。新增Node检查覆盖中间节点、未受影响上游、非100基准、负值及缺失点拒绝；实际无界面浏览器逐点比对档案数据通过。
