# 给定网络的FDNA参数拟合与依赖分析

这里是在正式基线 `288f590` 上继续开发的独立目录。保留桌面目录及原工作树的已有变动；`BASELINE.json` 记录来源。已有七节点实验和剩余16组诊断均未覆盖或删除。

本次新增的主线包括3/5输入核心验证、统一网络与SE数据入口、11节点18边独立生成演示，以及参数、预测、节点退化和传播路径四层分析。代码不会从拓扑推断真实依赖结构，也不会把生成机制系数或表7参数当作待拟合参数真值。

## 使用统一入口

新增拟合前入口 `fdna.network_preflight`：用 `--network 网络.json --templates --output-dir 新目录` 生成空白SE模板；用 `--network 网络.json --samples 已填写SE.csv --config 配置.json --output-dir 检查新目录` 检查数据，不运行拟合器。宽表、长表和JSON模板见 `../generated/汇报用/25_真实SE输入准备/填写模板`。模板中的SE均为空，不能作为真实数据或足量样本使用。

在此目录运行，Python环境沿用上一级 `.venv`：

```powershell
Set-Location 'C:\Users\Lenovo\Desktop\链\fdna_workflow'
& '..\.venv\Scripts\python.exe' -B -m fdna.network_workflow --network '..\generated\汇报用\22_11节点完整流程演示\输入_拓扑.json' --samples '..\generated\汇报用\22_11节点完整流程演示\输入_SE宽表.csv' --config '..\generated\汇报用\22_11节点完整流程演示\输入_拟合配置.json' --output-dir '..\generated\汇报用\网络拟合_新运行'
```

长表另加 `--layout long`；JSON记录直接读取，不需要layout设置。输出目录必须不存在或为空，避免覆盖历史结果。

网络JSON只有 `id`、`nodes`、`edges`；每条边只有 `feeder`、`receiver`。第一版支持DAG，拒绝环路、自指、重复边、未知节点。网络提供候选供给关系，拟合仍需要多条对应的节点SE记录。

CSV宽表的必需元数据为 `sample_id,base_case_id,scenario_id,fit_group,split`，其余列为节点编号，取值为0到100的SE。长表使用相同元数据及 `node_id,se`。相同基础实验的衍生记录必须同属训练或留出；`split`只允许 `train`、`holdout`。

`fit_group`决定哪批记录共用一套参数。默认 `pool_scenarios=false`；同组跨多个场景时，只有明确同意场景共享参数才可设为true。缺失值留空或null，不补0；每个接受节点保存自己的排除记录。训练样本不足的节点保留失败状态，其下游递推标为受阻。

真实数据使用 `input_role=observed`；供给和目标均来自实测SE，不假装有干净真值。模拟自检使用 `input_role=clean_predictors_observed_targets`，宽表另外提供 `predictor:节点编号` 列，或长表提供 `predictor_se`。节点目标仍取观测SE。输入测量误差尚未建模，指标方向和归一化须由数据提供方明确。

模型设置支持基础式、固定δ和自由δ，保持α∈[0,1]、β∈[0,100]；δ按接受节点登记，不按样本估计。使用中性与随机多初值，只按训练损失选解；预测不裁剪。

## 已运行的汇报产物

- `../generated/汇报用/21_多输入核心验证`：72次拟合、3张PNG及SVG、参数恢复表、逐条预测和完整诊断。
- `../generated/汇报用/22_11节点完整流程演示`：11节点18边网络、独立机制、三种输入示例、90次局部拟合、5张PNG及SVG、边参数、节点状态、退化影响和传播路径。
- `../generated/汇报用/23_统一入口与验收`：回归测试、独立标量复核、输入契约和代码快照。

PNG用于汇报，SVG用于缩放编辑；没有PDF。图中重复分布和样本SD均不是置信区间。

## 复跑与验证

```powershell
& '..\.venv\Scripts\python.exe' -B -m fdna.multi_input_recovery --config data/fdna/multi_input_recovery.json --output-dir '..\generated\汇报用\多输入验证_新运行'
& '..\.venv\Scripts\python.exe' -B -m fdna.workflow_demo --output-dir '..\generated\汇报用\11节点演示_新运行'
& '..\.venv\Scripts\python.exe' -B run_workflow_checks.py
& '..\.venv\Scripts\python.exe' -B verify_workflow_results.py
```

多输入正式配置在开发试运行后冻结：3次独立重复、384训练/192留出、σ=0/2、12起点。恢复组检查无噪声参数恢复；诊断组检查约束不足告警和预测/扰动记录，不要求任意参数唯一恢复，也不要求当前有限扰动必然可行。诊断组留出误差为零不是验收条件。含噪组不要求精确参数恢复。

基础式已知参数自检使用δ=0生成目标，固定/自由δ自检使用相同δ=-3目标。因此自检图不作为跨不同目标的模型优劣对照。11节点独立机制演示中的三模型则使用完全相同的目标与划分。

## 分析边界

局部满秩不证明全局唯一；有限扰动仅说明当前输入上的预测响应。触界、约束不足和多初值参数跨度均随结果输出，不以单个α或β值给出确定性重要度排名。

退化分析固定模型与根输入，明确暂停被干预中间节点的入边，重新计算后代。基准为各组按sample_id排序的首条留出记录；保留比例为0与0.5，不根据响应挑样本。结构路径可能数值不活跃，多路径影响不简单相加。训练输入范围外的推演会被标记；该模型内情景推演不自动等同于真实因果效应。

现阶段完整流程能运行，不表示拟合误差、参数识别或输出范围问题已经全部解决。剩余16组诊断仍暂缓，真实数据校准待数据可用后开展。


## 多基准追加分析

冻结已有模型，按编号等距选取最多10条留出基准，重算退化传播并导出3张PNG/SVG及结果说明，不调用拟合器。从本目录运行：

```powershell
& '..\.venv\Scripts\python.exe' -B -m fdna.dependency_replay --report '../generated/汇报用/22_11节点完整流程演示/workflow_report.json' --samples '../generated/汇报用/22_11节点完整流程演示/输入_SE记录.json' --baseline-count 10 --figure-group-suffix sigma0 --output-dir '../generated/汇报用/多基准退化_新运行'
```

拟合配置的analysis可设baseline_policy为first_holdout（默认）、all_holdout或evenly_spaced_holdout（需baseline_count>=2）。区间为基准间描述性分位数，不是置信区间；不同重复的拟合参数也可不同。新预检查显式提示留出供给超训练范围和独立基础训练样本不足，历史第25包保留，新检查见第27包。

## 限制分支解释

已有多基准结果可进一步核对SOD均值、各条COD候选和退化前后的分支变化，并输出3张PNG/SVG与文字说明。从本目录运行：

```powershell
& '..\.venv\Scripts\python.exe' -B -m fdna.branch_explanation --report '../generated/汇报用/22_11节点完整流程演示/workflow_report.json' --samples '../generated/汇报用/22_11节点完整流程演示/输入_SE记录.json' --replay-dir '../generated/汇报用/26_多基准退化分析与复核' --figure-group-suffix sigma0 --output-dir '../generated/汇报用/分支解释_新运行'
```

唯一SOD分支的局部导数为αᵢ/n；唯一COD分支对应输入的局部导数为1，其余为0。并列或近并列保留多候选，不报告唯一导数；局部零斜率不等于大幅退化无效。分支、参数可辨识和真实因果关系分别解释。完整说明见fdna/NETWORK_WORKFLOW.md；本轮图文在第28包，验收在第29包。
