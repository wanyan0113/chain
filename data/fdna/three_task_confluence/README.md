# 三任务分叉汇合端到端案例

本案例由实际HermiT推理、候选链生成和组网选优产生，再通过显式产品交付契约转换为能力网。全部业务数据为独立编制的合成数据，不是十五实体案例的子集。

三个任务分别为T1标定、T2调校、T3封缄。每个任务均有探知O、协调C、具现F三个环节，每环节一个成员；协调环节有两个候选成员，由统一规则和评分选出一个。任务按T1、T2、T3先后执行，产品依赖具有分叉和汇合，不表示三个任务并行执行。

```mermaid
flowchart LR
  subgraph T1[任务1：标定]
    O1 --> C1 --> F1
  end
  subgraph T2[任务2：调校]
    O2 --> C2 --> F2
  end
  subgraph T3[任务3：封缄]
    O3 --> C3 --> F3
  end
  F1 --> C2
  F1 --> C3
  F2 --> C3
```

F1完成产品被T2和T3复用，形成分叉；C3接收O3、F1、F2三项产品，形成汇合。F1到C3既有直接交付，也有经C2、F2的另一条依赖路线。依赖不是通过合并同名成员或自动添加传递边产生的。

- `source_document.json`：原始三任务、12个候选成员、规则、链路及时间/资源约束。
- `knowledge/three-task-confluence.ttl`（仓库根目录下）：独立本体扩展，HermiT推导任务能力需求和成员角色/能力。输入没有手填所需能力或成员角色。
- `mapping.json`：实际选中报告绑定的审查映射，含3个跨任务产品交付契约。
- `input.json`、`config.json`：由映射编译得到的9节点9边能力DAG及显式FDNA情景配置，可直接导入网页。

FDNA参数是合成工作假设：链内边alpha=.65、beta=18；跨任务边alpha=.45、beta=12。使用3组预先声明的根产品SE基准，任务产出权重T1=.2、T2=.3、T3=.5。不把成员精度、链评分或网络评分当作SE。结构分析始终是有向无权图，每条边距离1，不把上述参数当边权。

从头复跑：

```powershell
.\.venv\Scripts\python.exe -B -m workflow_tools.verify_confluence_case --output-dir generated/confluence-new
```

输出目录必须不存在或为空。脚本实际调用设计CLI及HermiT，核验规范RDF，独立枚举8种组网组合，再生成映射、编译能力网并运行全部节点、边、路径、组合和结构分析。网页也可选择“三任务分叉汇合 · 完整推理生成案例”；网页加载已生成输入并重算分析，不在每次点击时重新执行OWL与选优。

完整过程、发现的问题和验收证据见 [案例验收说明](../../../docs/edge-path-analysis/confluence-case/README.md)。
