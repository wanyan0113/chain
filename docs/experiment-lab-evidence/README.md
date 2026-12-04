# 网页演示的固定实验依据

2026年12月4日清理重复运行产物时，将汇报依赖的三次实验压缩归档到此目录。每个实验的`run.zip`保留原输入、报告、摘要和运行记录，`summary.json`单独保留便于查阅。压缩前后逐文件SHA256核对通过。

| 实验编号 | 内容 |
| --- | --- |
| d5398b52aabb4d11a8317b28b7a7c825 | 取消T1解析需求，30条候选 |
| de1d642a0d6e48f5ade4494ab4db2798 | 再将解析误差改为0.2，19条候选 |
| 4986514f6835462dade56ce98130a0a5 | 成员201运行中故障，恢复方案排序 |

报告中的旧`generated/experiment-lab/实验编号`地址现对应本目录的同编号归档。完整报告位于`run.zip`中的`report.json`，可用压缩软件打开。新运行仍写入`generated/experiment-lab/`，历史归档不伪装为当前运行任务。

网页默认观测站与三／五环节基线另存于`docs/task-flow/*/evidence/`；十五实体默认正常网及中继规范运行保留于`formation_generator/selected_small_case/runs/`。
