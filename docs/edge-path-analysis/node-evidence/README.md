# 节点分析与实际已选计划接入验收

日期：2026年12月4日。

相关扩展回归93项全部通过：

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_fdna_node_analysis tests.test_edge_analysis_lab tests.test_fdna_edge_analysis tests.test_experiment_lab tests.test_member_analysis_lab tests.test_excel_entry tests.test_unified_excel tests.test_evidence_web -q
```

补充网页预设和节点图下载检查后，最终专项45项通过：

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_fdna_node_analysis tests.test_edge_analysis_lab tests.test_fdna_edge_analysis -q
```

集成验收包含三角色、多环节、本体推理、通用DAG、三种冻结模型以及十五实体已有已选计划。新增节点干预共独立核验510个状态、4050个节点值，最大误差 `2.842170943040401e-14`；原边与路径核验同时通过。十五实体原报告复核包含94080组独立参考组合、5118组可行网，匹配已选结果；其节点分析另核验90个状态、810个值。

复跑命令与范围说明见 [节点分析说明](../node-analysis.md)，精确输入来源摘要和结果见 [集成验收摘要](integration.json)。摘要中的源码哈希记录运行时文件内容；提交哈希指运行前的HEAD，不表示未提交实现已包含在该旧提交内。

浏览器验收使用独立无头Edge/CDP，实际执行三次计算，覆盖节点表格、明细、图表、保留比例与共同基准切换、冻结模型切换、业务预设和成员环节映射、下载、刷新恢复及390像素布局，无未捕获JavaScript异常。截图另经目视检查。这不等同于原生交互浏览器的人工验收。

```powershell
node workflow_tools/check_edge_analysis_browser.mjs --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' --profile tmp/node_web_browser_profile_20261204_release --output-dir generated/node_web_browser_20261204_release --url http://127.0.0.1:8771 --fitted-dir generated/node_business_20261204_release/frozen_fits/inputs
```

- [浏览器验收数据](browser-check.json)
- [节点排名与明细](desktop.png)
- [手机节点布局](mobile.png)
- [十五实体已选计划结果](selected-business.png)

本次完成实现、数值及来源衔接验证。真实成员计划来自已生成报告，产品依赖、FDNA参数与SE仍是显式模拟假设，未获得实测业务效能或因果依赖证据。不包含同环节多成员融合、动态级联或备用恢复。
