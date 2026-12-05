# 能力依赖网瓶颈边与脆弱路径分析

本模块在冻结的FDNA模型上模拟指定接收端的供给质量下降，输出依赖边损失排名、限制分支、局部敏感路径、路径边集合联合受损及双边组合分析。它保留依赖边、输入数量、α、β和δ，不重新拟合，不进行备用切换。

任务依据见 [任务书](../需要修改/能力依赖网瓶颈边与脆弱路径分析_任务书.md)。成员网R和成员失效恢复分析仍为独立路径。

## 快速运行

仓库根目录运行，输出目录须不存在或为空：

```powershell
.\.venv\Scripts\python.exe -B -m fdna.edge_analysis_io --input data/fdna/edge_path_analysis/input.json --config data/fdna/edge_path_analysis/config.json --output-dir generated/edge-path-demo
```

固定案例为6节点6边的多根、多末端汇合能力网，参数和根输入均明确标为合成假设。T、U为该案例明确登记的评价目标，等权。它不代表实际系统参数校准。

从现有拟合报告继续分析：

```powershell
.\.venv\Scripts\python.exe -B -m fdna.edge_analysis_io --report generated/my-fit/workflow_report.json --samples my_samples.csv --layout wide --config my_edge_config.json --output-dir generated/my-edge-analysis
```

其中报告路径以实际 `network_workflow` 输出为准。样本支持既有JSON、CSV宽表与长表；样本摘要须与报告绑定。基础式、固定δ与自由δ已拟合版本分别分析，δ始终冻结。可通过 `--mapping compiled/衔接依据与审查.json` 关联转换器的侧车，核对实例集合与已导出边；未提供时明确标为未关联成员来源。

## 输入约定

直接模型输入的必需字段为 `id`、`model`、`basis`、`data_kind`、`scenarios`。model采用现有FDNA模型契约；每个scenario须且仅含 `id`、`basis`、`node_values`，只提供根节点SE。data_kind为simulated或observed。

可选字段：

- `extension`：现有逐接受节点δ扩展契约。
- `training_ranges`：`接收节点 → 直接供给节点 → [下界,上界]`，检查的是各接收端实际使用的输入，包含受损变换。
- `mapping`：转换器输出的完整衔接侧车。来源摘要和环节、成员、产品信息随模型归档，不重建未经登记的产品依赖。

参考配置见 `data/fdna/edge_path_analysis/config.json`。配置拒绝缺失必填项和未知字段，主要字段如下：

| 配置 | 说明 |
| --- | --- |
| targets、weight_basis | 显式评价目标和非负权重及依据；权重自动归一化并同时保存原值 |
| retained_fractions、primary_fraction | 独立单边受损档位及主要排名档位；必须包含1，不允许重复 |
| baseline_policy | all_holdout、first_holdout或evenly_spaced_holdout；直接输入对应显式场景集合 |
| baseline_count | 仅用于等距策略，至少2；不按损失或目标响应挑选样本 |
| path_sources | 显式路径源；还自动加入每条依赖边接收端，以覆盖边受损后的传播起点 |
| max_paths、max_path_states | 路径输出数量和搜索状态上限；触限标记截断，已有路径仅为部分范围 |
| combination_fraction、combination_budget | 联合及累计受损的统一保留比例和受损边数预算 |
| random_seed、random_repetitions | 固定种子随机顺序对照 |
| max_evaluations | 整次分析实际核心重算上限；超限报错，不发布部分排名 |
| tolerance、tie_tolerance、branch_tolerance | 独立数值核验、排名并列、近并列限制分支的不同容差 |
| difference_step | SE单位的局部差分步长；只在未切换唯一分支时核验 |
| thresholds | 可选；须完整覆盖所有评价目标，输出达标目标权重比例 |

组合预算大于实际边数时，结果明确记录effective_budget为实际边数。完整双边枚举必须在声明预算内完成，不能只分析部分双边组合却输出完整排名。

## 如何解释结果

主评价量为 `J = Σ w_t × O_t / 100`。损失为基准J减受损J；相对损失只在基准J大于容差时报告。逐目标SE损失也单独保存，不因目标缺失而重分配权重。

边e=(u,v)的受损输入为 `r × 当前O_u`，只改变v的这一项输入，同时作用于对应SOD和COD项。它不修改u本身或其通往其他接收端的输入。r=0代表该项输入质量为零，不自动等于任务失效或物理通道删除。

正式边排名使用所有边、所有已登记退化档位共同有效的基准，避免按边选择不同样本。当前采用保守规则：整个声明网络的节点值均须已知且在[0,100]内；因此无关分量存在缺失时也会阻止该基准进入正式排名。原始记录继续保存。没有共同有效基准时状态为not_rankable，不输出假零排名。

越界与训练外推分别保留：越界不裁剪，不进入正式排名；外推可进入标明条件的模型情景排名，并另报所有比较情景均处于已登记训练范围内的共同子集。未提供全部训练范围表示覆盖未核验，不标记为覆盖通过。

功能关键边与当前限制边分别解释。COD可以定位具体供给边；SOD为联合均值分支。精确或近并列分支报告候选集合及斜率区间，不任意指定唯一导数。大幅退化可能造成分支切换，所以基准局部斜率不能代替有限损失。

路径结果分开输出：

1. 结构可达路径及源报告实例映射。
2. r=1完整基准下的局部路径增益，单位为目标SE/源节点SE；只有路径各环节均为唯一活动分支且基准合法时报告单值。不同边数分组排序，不混成唯一全网分数。
3. 路径所含边同时受损的全网响应，按相同边数预算分组比较，保存响应路径节点、目标是否变化及分支切换位置。

第三项是联合暴露情景，不能解释为该路径独占贡献。有限损失不可相加；只有完整枚举且固定可微分支的小扰动条件下，路径局部增益之和才与整网导数核对。

双边组合输出全枚举结果和 `组合损失－两个单边损失之和`。累计曲线包含原网损失静态排序、自适应贪心、边介数、目标可达数与固定种子随机顺序。静态与贪心顺序使用同一双边共同有效样本群，曲线再次使用各策略共同有效群。两份清单分别保存，不能把样本变更解释成恢复能力。

若自适应步骤中任一待比较候选在该共同样本群越界，停止该策略并标记blocked_candidate_outside_common_domain，保留已完成前缀，不跳过无效候选伪造完整贪心结果。贪心和静态排序均不宣称一般预算下的全局最优；只有双边全枚举范围具有穷举对照意义。

## 输出与独立核验

输出包括完整JSON、输入与配置快照、逐条边响应、边排名、覆盖内排名、分支明细、排名稳定性、路径明细、组合非加性和累计曲线CSV，以及中文说明和四类PNG图表。manifest.json记录产物摘要。CLI同时记录输入、源码文件摘要和Git提交号，以便识别未提交源码和后续变更。

`fdna.edge_analysis_verify.verify` 不调用生产求值器或边输入变换函数，独立重算归档中的全部状态、J、损失、共同基准均值及组合非加性；另检查非后代不变、单调性、局部差分、路径乘积以及完整可微路径增益和与整网差分的一致性。并列或差分跨分支时明确记录跳过，不算作导数验证通过。

## 集成复跑

```powershell
.\.venv\Scripts\python.exe -B -m workflow_tools.verify_edge_path_analysis --output-dir generated/edge-path-acceptance
.\.venv\Scripts\python.exe -B -m unittest tests.test_fdna_edge_analysis tests.test_bridge_ordered_steps tests.test_bridge_intake tests.test_equipment_bridge tests.test_fdna_additive tests.test_fdna_branch_explanation
```

集成脚本实际调用设计程序与本体推理，完成三角色选中网、含3/4/5环节的选中网、通用多输入DAG及三种冻结拟合模型四组案例。映射确认由脚本登记为合成验收假设，原始待审草稿、确认映射和源报告均保留；不是专家或真实系统依赖验证。

网页接入现已提供，入口为 `/experiment-lab/edge-analysis`，详见[网页操作说明](../docs/edge-path-analysis/web.md)。继续不包含同环节多成员融合、备用搜索、动态级联失效、强化学习或参数不确定性置信区间。

同一分析入口现已增加整体关键节点排名：将节点输出钳制为完整基准输出的指定比例，按相同任务目标和权重计算整网损失，输出共同基准、覆盖内排名、稳定性、下游响应和独立标量核验。另接入十五实体实际生成的已选计划，其FDNA映射、参数与SE仍为明确的模拟假设。详见[节点分析与案例说明](../docs/edge-path-analysis/node-analysis.md)。

现已补充[能力网统一图分析与FDNA对照](../docs/edge-path-analysis/graph-analysis.md)：有向无权DAG的度、节点介数、上下游接近及调和中心性独立计算，每边距离1，FDNA参数不作边权。独立入口为 `python -B -m fdna.graph_analysis_io`；原联合入口也会输出结构指标和功能排名对照。

新增[三任务分叉汇合端到端案例](../docs/edge-path-analysis/confluence-case/README.md)：实际执行HermiT、成员筛选和选网，通过显式跨任务产品契约编译9节点9边连通能力网，并核验节点、边、路径、组合及结构分析。跨链编译需绑定原始设计输入、先后约束、交付时间、直接通信和产品消费证据，不自动从成员共享或链间关系推断依赖。
