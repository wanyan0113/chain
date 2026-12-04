"""Compare four predictors on the frozen two-parent 90/30 split."""
from pathlib import Path
import csv
import hashlib
import json
import math
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fdna.workflow_common import make_model, settings, predict_receiver, parameter_flags
from fdna.fitting import fit_parameters
from fdna.structure import digest


def main():
    source = ROOT / 'generated/关于优化/22_原生成器双上游120样本/生成数据.json'
    out = source.parent / '预测方法比较'
    if out.exists() and any(p.name != 'protocol.json' for p in out.iterdir()):
        raise RuntimeError('拒绝覆盖已有实验结果')
    records = json.loads(source.read_text(encoding='utf-8'))
    # Canonical train-then-holdout order permits checking production saved predictions.
    records = sorted(records, key=lambda r: (r['split'] != 'train', r['sample_id']))
    x = np.array([[r['node_values'][n] for n in ['U1', 'U2']] for r in records])
    y = np.array([r['node_values']['Y'] for r in records])
    mask = np.array([r['split'] == 'train' for r in records])
    assert mask.sum() == 90 and (~mask).sum() == 30
    model = make_model(dict(id='two_parent_120', nodes=['U1', 'U2', 'Y'],
                            edges=[dict(feeder=n, receiver='Y') for n in ['U1', 'U2']]))
    samples = dict(format_version='1.0', id='two_parent_120', data_kind='method_check',
                   basis='原生成器双上游120样本；冻结90/30划分；无噪声。',
                   case_sha256=digest(model), records=[dict(id=r['sample_id'], split=r['split'], node_values=r['node_values']) for r in records])
    protocol = dict(seed=20261202, starts=6, max_nfev=1500, delta_bounds=[-10, 10],
                    training_count=90, holdout_count=30,
                    selection='训练损失选择起点；留出集不参与拟合或配置选择',
                    source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                    prediction_clipping=False)
    out.mkdir(exist_ok=True)
    def save(name, value):
        (out / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    save('protocol.json', protocol)
    design = np.column_stack([np.ones(len(x)), x])
    coef = np.linalg.lstsq(design[mask], y[mask], rcond=None)[0]
    predictions = {'训练均值': np.full(len(y), y[mask].mean()), '线性回归': design @ coef}
    fits, flags = {}, {}
    difference = 0.0
    for mode, label in [('base', '基础FDNA'), ('free_delta', '自由δ FDNA')]:
        fit = fit_parameters(model, samples, settings(mode, ['Y'], seed=20261202,
                             starts=6, max_nfev=1500, delta_bounds=(-10, 10)))
        fits[label] = fit
        receiver = fit['receivers'][0]
        if receiver['status'] != 'fitted':
            save('failed_fit.json', fit)
            raise RuntimeError(label + '拟合未成功')
        pred = np.array([predict_receiver(receiver, r['node_values']) for r in records])
        saved = [r['predicted'] for split in ['train', 'holdout'] for r in receiver['metrics'][split]['rows']]
        difference = max(difference, float(np.max(np.abs(pred - saved))))
        predictions[label] = pred
        flags[label] = parameter_flags(receiver)
        print(label + '拟合完成', flush=True)
    assert difference < 1e-10
    metrics = []
    for label, pred in predictions.items():
        assert np.isfinite(pred).all()
        for split, selected in [('train', mask), ('holdout', ~mask)]:
            error = pred[selected] - y[selected]
            metrics.append(dict(method=label, split=split, n=int(selected.sum()),
                                rmse=float(np.sqrt(np.mean(error ** 2))),
                                mae=float(np.mean(np.abs(error))),
                                max_absolute_error=float(np.max(np.abs(error)))))
    save('完整拟合结果.json', dict(fits=fits, flags=flags, ols_coefficients=coef.tolist(),
                                  training_mean=float(y[mask].mean())))
    save('评价指标.json', metrics)
    save('核验.json', dict(passed=True, saved_prediction_max_difference=difference,
                           source_unchanged=hashlib.sha256(source.read_bytes()).hexdigest() == protocol['source_sha256']))
    with (out / '逐样本预测.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['sample_id', 'split', 'U1', 'U2', 'Y'] + list(predictions))
        writer.writeheader()
        for i, r in enumerate(records):
            writer.writerow(dict(sample_id=r['sample_id'], split=r['split'], **r['node_values'],
                                  **{k: float(v[i]) for k, v in predictions.items()}))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['font.sans-serif'] = ['Microsoft YaHei']
    plt.rcParams['axes.unicode_minus'] = False
    fig, axes = plt.subplots(1, 4, figsize=(14, 3.8), constrained_layout=True)
    for ax, (label, pred) in zip(axes, predictions.items()):
        ax.scatter(y[~mask], pred[~mask], s=24, alpha=.8)
        ax.plot([0, 100], [0, 100], '--', color='gray')
        score = next(m['rmse'] for m in metrics if m['method'] == label and m['split'] == 'holdout')
        ax.set(title=f'{label}\nRMSE={score:.4f}', xlabel='生成值（SE点）', ylabel='预测值（SE点）',
               xlim=(0, 100), ylim=(0, 100))
        ax.grid(alpha=.2)
    fig.suptitle('同一批30组留出样本；虚线为预测值等于生成值')
    fig.savefig(out / '留出预测对比.png', dpi=180)
    plt.close(fig)
    lines = ['# 双上游120组数据：预测方法比较', '',
             '仅使用已生成的这一批数据：90组训练、30组留出，划分不变。未增加场景、噪声或重复实验。', '',
             '四种方法使用相同的U1/U2输入预测Y。线性回归含截距；训练均值始终预测90组训练Y的均值。两种FDNA调用项目原有拟合接口，6个固定种子起点，仅按训练损失选择；自由δ范围为[-10,10]。没有把生成公式或参数交给拟合，也不裁剪预测值。', '',
             '| 方法 | 训练RMSE | 留出RMSE | 留出MAE |', '| --- | ---: | ---: | ---: |']
    for label in predictions:
        train = next(m for m in metrics if m['method'] == label and m['split'] == 'train')
        test = next(m for m in metrics if m['method'] == label and m['split'] == 'holdout')
        lines.append(f"| {label} | {train['rmse']:.4f} | {test['rmse']:.4f} | {test['mae']:.4f} |")
    winner = min((m for m in metrics if m['split'] == 'holdout'), key=lambda m: m['rmse'])
    lines += ['', f"本次留出RMSE最低的是**{winner['method']}**。RMSE为预测误差平方取平均后开平方，单位为SE点，越小越好。", '',
              '## 如何理解', '',
              '生成机制是几何融合Y=0.84994√(U1×U2)，不是显式的较弱上游瓶颈。双上游本身不保证FDNA优于线性回归；应依据本表结果判断本次预测效果。',
              '这批数据没有过程噪声和观测噪声，误差主要体现拟合模型对该机制的近似程度。这里只做一次固定划分比较，不能据此断言一般性能优劣，也不能当作瓶颈切换验证。',
              '基础FDNA的参数约束与本次低于上游的几何融合输出未必相容；自由δ可平移输出，但仍是分段形式，并不自动等于几何融合。',
              '预测误差低不代表α、β、δ唯一可辨识。边界、局部秩及多起点差异标记见完整拟合结果.json；本次不依据留出误差调整拟合设置。', '',
              '![留出预测对比](留出预测对比.png)', '',
              '逐样本输入、生成值和四种预测见逐样本预测.csv；全部参数与拟合诊断见完整拟合结果.json。原数据、生成器核心及汇报文档未修改。', '',
              '复现：`.\\.venv\\Scripts\\python.exe -B workflow_tools/compare_two_parent_120.py`（输出目录须为空或不存在）。']
    (out / '结果说明.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    save('manifest.json', {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in out.iterdir() if p.is_file()})
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
