# 共用协调成员案例输入

源输入包含三个同时开始的任务、三个探知成员、三个具现成员，以及两个可供选择的协调成员。实际推理与选网结果为三个任务都使用容量3的C_shared；容量改为2时会有一个任务改选C_alt。

- `source_document.json`：实际运行的原始设计输入。
- `member_topology.json`：7节点6边的成员结构投影，仅作成员图手算对照，不当作能力产品依赖。
- `product_input.json`、`product_config.json`：实际转换器输出的任务产品模型。共享成员保留为三个关联状态，9节点6边，未合并。
- `condition_input.json`、`condition_config.json`：额外显式声明共同可用条件的能力模型，10节点9边。**不是自动转换结果**，不合并任务状态。

模型与配置文件可成对导入现有FDNA网页。完整复跑、手算值和边界说明见 [验收报告](../../../docs/edge-path-analysis/shared-coordinator/README.md)。
