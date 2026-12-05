# 无权结构独立输入

`topology.json` 是菱形依赖加一个孤立节点的合成拓扑，不含FDNA参数、SE样本或任务权重。

运行 `python -B -m fdna.graph_analysis_io --input data/fdna/graph_analysis/topology.json --output-dir generated/graph-new`，或在能力网网页中选择“纯拓扑JSON”导入，再点“仅运行无权结构分析”。

全部定义、上下游方向、无权边界及FDNA对照见 [使用说明](../../../docs/edge-path-analysis/graph-analysis.md)。
