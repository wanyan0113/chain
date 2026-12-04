"""Build report illustrations from existing records without rerunning experiments."""
from pathlib import Path
import csv
import hashlib
import json
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
ASSETS = OUT / 'assets'


def main():
    ASSETS.mkdir(exist_ok=True)
    base = ROOT / 'generated/关于优化/03_同条件简单预测基线_核验版'
    records = list(csv.DictReader((base / '预测指标.csv').open(encoding='utf-8-sig', newline='')))
    chosen = [r for r in records if r['node'] == 'F1' and r['prediction'] == 'recursive'
              and r['evaluation_scope'] == 'common_records' and r['split'] == 'holdout']
    assert len(chosen) == 12
    baseline_figure = ROOT / 'generated/关于优化/06_汇报图表与说明_复核版/图表/03_四方法留出误差对照.png'
    shutil.copyfile(baseline_figure, ASSETS / 'fdna-baseline-original.png')
    original = ROOT / 'generated/关于优化/19_共同绝对值传播对照/01_相对与共同绝对值传播跨度.png'
    shutil.copyfile(original, ASSETS / 'fdna-common-input.png')
    svg = '''<svg xmlns="http://www.w3.org/2000/svg" width="1050" height="330" viewBox="0 0 1050 330">
<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0L8 4L0 8" fill="#637e74"/></marker></defs>
<rect width="1050" height="330" fill="white"/>
<g font-family="Microsoft YaHei, sans-serif" fill="#253b33" text-anchor="middle" font-size="16">
<g fill="#f0f5f1" stroke="#9ab7a6"><rect x="10" y="30" width="180" height="80" rx="8"/><rect x="225" y="30" width="180" height="80" rx="8"/><rect x="440" y="30" width="180" height="80" rx="8"/><rect x="655" y="30" width="180" height="80" rx="8"/><rect x="870" y="30" width="170" height="80" rx="8"/></g>
<text x="100" y="62">任务条件与目标</text><text x="100" y="90" font-size="13">初始状态与活动规则</text>
<text x="315" y="62">本体推理与规划</text><text x="315" y="90" font-size="13">能力需求与候选流程</text>
<text x="530" y="62">成员适配与成链</text><text x="530" y="90" font-size="13">属性 能力 连接约束</text>
<text x="745" y="62">跨流程联合选网</text><text x="745" y="90" font-size="13">时段及共享物理资源</text>
<text x="955" y="62">正常主用与备用</text><text x="955" y="90" font-size="13">故障后恢复排序</text>
<g stroke="#637e74" stroke-width="2" marker-end="url(#arrow)"><path d="M190 70H220"/><path d="M405 70H435"/><path d="M620 70H650"/><path d="M835 70H865"/></g>
<g fill="#f2f5f9" stroke="#a7b7c6"><rect x="300" y="195" width="220" height="80" rx="8"/><rect x="565" y="195" width="220" height="80" rx="8"/></g>
<path d="M745 110V160H410V190" fill="none" stroke="#637e74" stroke-width="2" stroke-dasharray="6 5" marker-end="url(#arrow)"/>
<path d="M520 235H558" stroke="#637e74" stroke-width="2" marker-end="url(#arrow)"/>
<text x="410" y="227">已登记能力依赖网</text><text x="410" y="254" font-size="13">另需观测SE及参数拟合数据</text>
<text x="675" y="227">FDNA拟合与传播分析</text><text x="675" y="254" font-size="13">预测对照和稳定性解释</text>
<text x="525" y="310" font-size="13" fill="#6b7c74">下方为独立分析路径 当前未反馈至上方正常选网评分</text>
</g></svg>'''
    (ASSETS / 'workflow.svg').write_text(svg, encoding='utf-8')
    paths = [base / '预测指标.csv', base / '独立标量复核.json', original,
             ROOT / 'generated/关于优化/19_共同绝对值传播对照/独立标量核验.json',
             ROOT / 'docs/task-flow/observatory-attribute/evidence/full-run.zip',
             ROOT / 'formation_generator/selected_small_case/runs/declared-work-optimization-v1/team_optimization.json',
             ROOT / 'formation_generator/selected_small_case/runs/relay-optimization-v1/team_optimization.json']
    paths.append(baseline_figure)
    for run in ['d5398b52aabb4d11a8317b28b7a7c825', 'de1d642a0d6e48f5ade4494ab4db2798', '4986514f6835462dade56ce98130a0a5']:
        paths.append(ROOT / f'docs/experiment-lab-evidence/{run}/summary.json')
    index = {'date': '2026-11-30', 'new_experiments_executed': False,
             'sources': [{'path': p.relative_to(ROOT).as_posix(), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths],
             'fdna_f1_recursive_common_records': chosen}
    # Check the main reported figures directly against the source archives.
    with zipfile.ZipFile(paths[4]) as z:
        entry = next(n for n in z.namelist() if n.endswith('joint_report.json'))
        report = json.loads(z.read(entry))
        assert len(report['candidates']) == 38
        lengths = sorted(len(report['candidates'][cid]['chain']['plan']['steps']) for cid in report['selected_candidate_ids'])
        assert lengths == [4, 5, 6]
    for folder, count in [('declared-work-optimization-v1', 144), ('relay-optimization-v1', 1187)]:
        p = ROOT / f'formation_generator/selected_small_case/runs/{folder}/team_optimization.json'
        r = json.loads(p.read_text(encoding='utf-8'))
        assert len(r['source_report']['candidates']) == count
        index[folder] = {'network': r['network'], 'chains': [
            {'task': r['source_report']['candidates'][cid]['task'],
             'members': [s['members'] for s in r['source_report']['candidates'][cid]['plan']['steps']],
             'metrics': r['raw_metrics'][cid]['metrics'], 'score': r['evaluation']['candidates'][cid]['score']}
            for cid in r['network']['chains']]}
    (OUT / 'evidence-index.json').write_text(json.dumps(index, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('Figures and source index built; source result checks passed.')


if __name__ == '__main__':
    main()
