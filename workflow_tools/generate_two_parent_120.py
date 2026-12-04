"""One two-parent dataset using the existing independent network generator."""
from pathlib import Path
import copy
import csv
import hashlib
import json
import math
import sys
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fdna.generation_network import NetworkGenerator


def main():
    source = ROOT / 'generated/关于两篇连接/06_完整场景全流程运行/03_事件与SE/主体状态与划分.json'
    preset = ROOT / 'data/fdna/generation_network_nodes.json'
    out = ROOT / 'generated/关于优化/22_原生成器双上游120样本'
    inputs = json.loads(source.read_text(encoding='utf-8-sig'))
    config = copy.deepcopy(json.loads(preset.read_text(encoding='utf-8-sig'))['nodes']['Q'])
    config.update(node_id='Y', parent_nodes=['U1', 'U2'], weights={'U1': 0.5, 'U2': 0.5})
    config['condition_function']['values']['E'] = 0.0
    network = dict(format_version='1.0', id='two_parent_120',
                   basis='两个独立来源状态共同影响一个下游；模拟补充案例。',
                   nodes=['U1', 'U2', 'Y'],
                   edges=[dict(feeder=p, receiver='Y') for p in ['U1', 'U2']])
    configs = dict(format_version='1.0', id='two_parent_geometric',
                   basis='复用现有Q节点几何融合参数，改为两个根输入，固定E=0。', nodes={'Y': config})
    generator = NetworkGenerator(network, configs)
    rows, records = [], []
    factor = (0.55 + 0.45 * 0.8) * (0.78 + 0.22 * 0.7)
    errors = []
    for item in inputs:
        roots = {'U1': 100 * item['states']['R1'], 'U2': 100 * item['states']['R2']}
        result = generator.evaluate(roots)
        values = result['node_values_clean']
        errors.append(abs(values['Y'] - factor * math.sqrt(roots['U1'] * roots['U2'])))
        rows.append(dict(base_case_id=item['base_case_id'], split=item['split'], **values))
        records.append(dict(sample_id=item['base_case_id'] + '_two_parent_e0',
                            base_case_id=item['base_case_id'], split=item['split'],
                            scenario_id='env_0', fit_group='env_0', node_values=values))
    counts = Counter(row['split'] for row in rows)
    assert len(rows) == len({r['base_case_id'] for r in rows}) == 120
    assert counts == {'train': 90, 'holdout': 30}, counts
    assert max(errors) < 1e-10
    assert all(math.isfinite(r[n]) and 0 <= r[n] <= 100 for r in rows for n in ['U1', 'U2', 'Y'])
    out.mkdir(parents=True, exist_ok=True)
    def save(name, value):
        (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    save('network.json', network)
    save('generation_nodes.json', configs)
    save('原始输入与划分.json', inputs)
    save('生成数据.json', records)
    with (out / '生成数据.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['base_case_id', 'split', 'U1', 'U2', 'Y'])
        writer.writeheader()
        writer.writerows(rows)
    source_paths = [source, preset, Path(__file__).resolve(),
                    ROOT / 'fdna/generation.py',
                    ROOT / 'fdna/generation_network.py',
                    ROOT / 'fdna/generation_schema.json']
    audit = dict(samples=len(rows), split_counts=dict(counts), environment=0,
                 process_noise=0, observation_noise=0, formula_factor=factor,
                 max_independent_formula_error=max(errors), checks_passed=True,
                 output_ranges={n: [min(r[n] for r in rows), max(r[n] for r in rows)] for n in ['U1', 'U2', 'Y']},
                 source_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_paths})
    save('生成核验.json', audit)
    (out / '说明.md').write_text('''# 双上游120组模拟数据

## 本次只做什么

使用项目已有的 `NetworkGenerator` 和 `NodeGenerator`，生成 U1 → Y ← U2 一个双上游案例。共120组，训练90组、留出30组；仅环境E=0。未拟合FDNA、未比较预测方法，也未修改原案例、生成器核心代码或汇报文档。

## 输入从哪里来

复用 `06_完整场景全流程运行/03_事件与SE/主体状态与划分.json` 的全部基础样本编号、R1/R2状态及原始划分。U1=100×R1状态，U2=100×R2状态，均为0～100效能点。这里是将两路主体状态作为新案例的根输入，不是宣称原任务网已有这两条依赖边，也不是复用原案例的观测输出。

原06案例的输出由单上游微观事件生成器产生；本次输出由项目另一个已有的通用机制生成器产生。两者输入来源相同，输出机制不同。

## 输出怎样生成

复用 `generation_network_nodes.json` 中Q节点的几何融合配置：两路权重各0.5，C=0.8、M=0.7；将环境固定为E=0。其余系数保持现有配置。

`Y = 100 × (U1/100)^0.5 × (U2/100)^0.5 × (0.55+0.45C) × (0.78+0.22M) × (1−0.35E)`

即 `Y = 0.84994 × √(U1×U2)`。这些系数是项目已有的人工模拟设定，不是实测值，也不是FDNA拟合得到的α、β。两个上游都影响输出；它不是 `min(U1,U2)`，不具有显式的“较弱上游切换”规则。不能据此预先认定FDNA会胜过线性回归。

为先核对双上游生成流程，本次没有增加过程噪声或观测噪声；因此这是干净的机制数据，不能当作有噪观测预测实验的完整替代。文件内node_values为干净生成值。

## 文件与核验

- `生成数据.csv`：直接查看120行输入、输出及划分。
- `生成数据.json`：带sample_id、fit_group和node_values的记录列表。
- `network.json`、`generation_nodes.json`：双上游结构与全部生成参数。
- `原始输入与划分.json`：复用的原始状态及划分快照。
- `生成核验.json`：样本数、取值范围、独立公式复算误差、来源SHA256。

运行：在项目根目录执行 `.\\.venv\\Scripts\\python.exe -B workflow_tools/generate_two_parent_120.py`。
''', encoding='utf-8')
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
