# 统一无权图分析验收记录

日期：2026年12月5日。范围：有向无权能力DAG结构指标、独立入口、FDNA对照、网页及报告；不含加权图、关键路径和级联失效。

## 自动回归

以下111项测试全部通过：

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_fdna_graph_analysis tests.test_capability_structure_web tests.test_fdna_node_analysis tests.test_edge_analysis_lab tests.test_fdna_edge_analysis tests.test_experiment_lab tests.test_member_analysis_lab tests.test_excel_entry tests.test_unified_excel tests.test_evidence_web -q
```

包含手算单链、菱形路径分摊、小规模/断连/孤立边界、非法和加权请求、来源绑定、缺失FDNA、核验失败拒绝发布，以及54个确定性小DAG的独立核验和NetworkX 3.7交叉比较。交叉测试依赖声明于 `requirements-graph-test.txt`；生产代码使用自有算法，不调用NetworkX。

生产指标使用BFS/Brandes；独立实现采用Floyd距离与最短路径计数因子分解。明确对齐了NetworkX的有向归一化、端点排除、入向接近性默认方向、反向图出向接近性和调和原始值归一化。

## 案例集成与独立入口

实际执行：

```powershell
.\.venv\Scripts\python.exe -B -m workflow_tools.verify_node_business_analysis --output-dir generated/graph_business_20261205_release --team-report formation_generator/selected_small_case/runs/declared-work-optimization-v1/team_optimization.json
.\.venv\Scripts\python.exe -B -m fdna.graph_analysis_io --input data/fdna/graph_analysis/topology.json --output-dir generated/graph_standalone_20261205_release
.\.venv\Scripts\python.exe -B -m fdna.graph_analysis_io --model-input data/fdna/selected_business_analysis/input.json --output-dir generated/graph_selected_20261205_release
```

输出目录均须不存在或为空，重新运行请更换目录名。

三角色、多环节、通用汇合DAG、三种冻结拟合模型及十五实体已选计划均通过原FDNA和新增结构核验。共7个模型版本、51个节点结果、2040个结构数值检查，最大结构误差 `2.7755575615628914e-17`。三种冻结模型拥有同一拓扑，结构计算实际复用为1次，同时分别保留模型来源和功能排名。

纯拓扑独立入口核验5个节点/200个数值，十五实体模型投影独立入口核验9个节点/360个数值，均通过。完整联合与独立产物在上述本地目录，随仓库保留如下小型证据：

- [集成验收摘要](integration.json)
- [十五实体结构指标](selected-structure.json)
- [十五实体结构与功能对照](selected-comparison.json)
- [三种冻结模型拓扑复用记录](topology-reuse.json)

十五实体原报告重新独立复核，来源摘要仍为 `7b67eda01ad50011fe0c4599b3371770076962cdad30e0f4099accc8443f518a`；没有声称重新执行整轮选优。其他设计案例重新执行本体推理及生成。产品映射、FDNA参数与SE均保留显式模拟假设，不构成实测业务有效性证据。

## 浏览器

```powershell
node workflow_tools/check_edge_analysis_browser.mjs --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' --profile tmp/graph_browser_profile_20261205_release --output-dir generated/graph_browser_20261205_release --url http://127.0.0.1:8772 --fitted-dir generated/graph_business_20261205_release/frozen_fits/inputs
```

使用独立无头Edge/CDP，实际执行3次FDNA联合任务和1次独立结构任务。通过指标/上下游方向、FDNA档位和基准范围切换、节点突出、三模型选择、业务映射、纯拓扑独立运行、功能不可用留空、JSON/ZIP/图表下载、刷新不重算及390像素布局检查，无未捕获JS异常。截图经过目视检查；不将其称为原生交互浏览器人工验收。

- [浏览器验收数据](browser-check.json)
- [结构与功能对照截图](comparison.png)
- [十五实体对照截图](selected-business.png)
- [独立结构分析截图](standalone.png)
- [手机布局截图](mobile.png)

运行前HEAD为 `7212462`；当时未提交的源码内容由产物中的文件SHA256登记，不能把旧HEAD当作该实现的完整版本。最终提交由Git历史记录。
