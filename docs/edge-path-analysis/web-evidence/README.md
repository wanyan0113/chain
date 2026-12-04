# 网页接入验收记录

日期：2026年12月4日。

相关回归84项全部通过：

```powershell
.\.venv\Scripts\python.exe -B -m unittest tests.test_edge_analysis_lab tests.test_fdna_edge_analysis tests.test_experiment_lab tests.test_member_analysis_lab tests.test_excel_entry tests.test_unified_excel tests.test_evidence_web
```

浏览器验收命令：

```powershell
node workflow_tools/check_edge_analysis_browser.mjs --browser 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' --profile tmp/edge_web_browser_profile_20261204_release --output-dir generated/edge_web_browser_20261204_release --url http://127.0.0.1:8771 --fitted-dir generated/edge_path_acceptance_20261204_release/frozen_fits/inputs
```

使用独立无头Edge及CDP检查实际网页，完成两次显式计算；预览及刷新不触发计算。已核验输入导入、目标要求、结果和旧配置绑定、边与路径明细、图表、JSON与ZIP下载、三个冻结模型切换和390像素布局，未发现未捕获JavaScript异常。此记录不代表原生交互浏览器人工验收。

- [自动验收数据](browser-check.json)
- [桌面结果截图](desktop.png)
- [手机布局截图](mobile.png)
- [冻结模型切换截图](frozen-models.png)

冻结报告保持原始JSON文本以保留样本摘要；网页来源绑定将整数和等值浮点数统一编码，避免浏览器序列化导致误报，但仍检查实际输入变化。计算调用既有数值引擎并独立核验，本次不新增数学公式、备用恢复、动态级联及同环节多成员执行。
