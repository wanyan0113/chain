# 固定规划上的通信方案对照

启用方式为单独调用模块。正式总控没有导入该模块。仅使用已发布运行中的规划与正常条件 base 模型，生成器和基础 FDNA 各自计算。通信比例是规划假设，不能据此估计实际送达率、失效概率或设备健康。

## 操作

使用项目虚拟环境，在仓库根目录运行以下命令。输出选择归档外的新文件。命令通过 commit.json 和各阶段登记摘要核对读取的文件，保存根场景、网络、模型、设备路径、计划时间和基准收发值。原始 Run 保持只读。

    python -m fdna.relay_analysis D:/formation-runs/relay-a3-control-20261226-01 analysis/base.json
    python -m fdna.relay_analysis D:/formation-runs/relay-a3-control-20261226-01 analysis/compare.json --plan a.json --plan b.json --incremental

无 --plan 时只生成全 1 基准。即使 fdna/relay_plan.json 留在目录也不会被读取。可按下列示例从基准生成完整方案后自行编辑。

    import json
    from pathlib import Path
    base = json.loads(Path("analysis/base.json").read_bytes())
    rows = base["source"]["transfers"]
    curves = {}
    for row in rows:
        if row["device"] is not None:
            curves.setdefault(row["device"], []).append([row["start_ms"], row["end_ms"], 1])
    for uid, spans in curves.items():
        # 同设备重叠窗口应先合并成一个全覆盖区间
        curves[uid] = [[min(x[0] for x in spans), max(x[1] for x in spans), 1]]
    Path("a.json").write_text(json.dumps({"curves": curves}, indent=2), encoding="utf8")

每台物理设备对应有序的 [开始毫秒, 结束毫秒, 保留率] 数组。例如把某台设备的数组改为 [[0,1856,1],[1856,20000,0.731]]。只在该设备的实际消息全部落入且两段均有使用时适用。时间以固定计划起点为零，左闭右开，整条交接只允许落在一段内。显式方案要求覆盖所有中继，未变化设备填写 1。缺漏、重复键、未知设备、未匹配区间、重叠和跨段均拒绝。内部交接自动保留上游当前值。

输出 plans 按文件主名区分方案，包含方案原文和摘要、相对原始基准差值、每条边的当前发送和接收值、两套节点值以及重算节点。连续方案可分别读 delta_from_baseline 对比。增量模式在同一进程内按输入顺序复用未受影响的节点。每次调用从原档初始化；所有经过更改边的接收端及其后继均按拓扑序更新，禁止加载上次输出作为发送基准。固定模型的参数与训练集保持冻结。

## 合并记录

隔离快照 620918f 保留按文件存在性触发的 D 盘实验构造脚本。仅供历史核对，正式流程禁止使用该副本作为默认入口。独立模块不依赖实验预期值。A5 的 151 项对照中 6 份文件有来源绑定、输入摘要或模型标识差异。涉及生成配置、两个模型的正常条件模型及名义求值、比较清单。两种模式都有这些差异，无法单凭摘要变化认定由中继功能导致。字段证据保存在 A_isolated/review-off.json、review-on.json，包含在本地实验归档中。

A3 验证同一运行定义下联合网络发布前可恢复异常，32 阶段复用、319 文件通过。硬中断自动接管和下游报告恢复仍未验收。A5 采用隔离副本。独立入口仅做已发布规划回放，正式启用需单独批准。

## 合并评审补记（2026-12-27）

修复提交 [ac71bee](https://github.com/wanyan0113/chain/commit/ac71bee)。读取归档时校验相对路径，并对实际解析位置做范围检查。发布使用同目录临时文件与拒绝覆盖的硬链接。失败时只清理本次临时文件。输出文件系统须支持硬链接。

结果新增 format_version、incremental、plan_order。按方案成功完成后的插入顺序登记。校验时读取 JSON，移除顶层 result_sha256，使用 Python json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8") 的 SHA-256 与移除值比较。该摘要用于检查内容一致性，可信来源仍依赖独立保存的发布证据。

本次 tests.test_relay_analysis 共 6 项通过。覆盖越界路径及实际 Windows 目录联接、既有文件保护、发布失败清理、执行次序和元数据变更检测。A3 已发布归档增量回放顺序为 plan-b → plan-a-matched，重算摘要一致，值为 2e24493099a883c325946fd9aecc9beccbec8f35d10cf52c2333ca81122350b4。该摘要包含本轮计时，仅对应本次文件。验证范围为独立入口，未重跑总控。正式启用仍需审批。
