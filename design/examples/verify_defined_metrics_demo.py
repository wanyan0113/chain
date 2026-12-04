"""Check hand-calculated nondegenerate scores through the full design CLI.

Run: python -B -m design.examples.verify_defined_metrics_demo
"""
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime
import io
import json
import math
from pathlib import Path
import uuid

from design.__main__ import main as design_cli

ROOT = Path(__file__).resolve().parents[2]
INPUT = Path(__file__).with_name('three_task_defined_metrics_demo.json')

# Hand calculations, independent of the normalization implementation.
# Each value is (normalized time, normalized accuracy, normalized cost, score).
EXPECTED = {
    'T1': {'A1': (1, 0, 0, .3), 'A2': (.5, .5, .5, .5), 'A3': (0, 1, 1, .7)},
    'T2': {'A2': (1, 0, 0, .3), 'A3': (0, 1, 1, .7)},
    'T3': {'A1': (1, 0, 0, .3), 'A2': (0, 1, 1, .7)},
}
RAW = {'A1': (3, .8, 10), 'A2': (5, .9, 7), 'A3': (7, 1., 4)}


def main():
    source = json.loads(INPUT.read_text(encoding='utf-8'))
    output = ROOT / 'generated/defined_metrics_demo' / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
    results = []
    baseline = None
    for name, equal_score, method in [('equal_0', 0, 'branch_and_bound'),
                                       ('equal_05', .5, 'branch_and_bound'),
                                       ('equal_1', 1, 'branch_and_bound'),
                                       ('exhaustive', .5, 'exhaustive')]:
        doc = deepcopy(source)
        doc['policies'].update(equal_metric_score=equal_score, network_search_method=method)
        folder = output / name
        folder.mkdir(parents=True)
        input_path = folder / 'input.json'
        input_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        captured = io.StringIO()
        with redirect_stdout(captured):
            code = design_cli(['run', str(input_path), '--output-dir', str(folder), '--require-canonical'])
        report = json.loads(captured.getvalue())
        assert code == 0 and report['status'] == 'complete', (name, report)
        assert report['owl_reasoning']['status'] == 'passed'
        assert report['rdf_validation']['ERROR'] == report['rdf_validation']['WARN'] == 0
        assert (folder / 'design.ttl').is_file()
        selected = {}
        for task in report['tasks']:
            expected = EXPECTED[task['task']]
            actual = {chain['artifacts']['manifestation']: chain for chain in task['chains']}
            assert set(actual) == set(expected), (name, task['task'], actual.keys())
            for metric in ('time', 'accuracy', 'cost'):
                values = [chain['metrics'][metric] for chain in actual.values()]
                assert min(values) < max(values), (task['task'], metric, values)
            for artifact, chain in actual.items():
                values = tuple(chain['normalized'][key] for key in ('time', 'accuracy', 'cost')) + (chain['score'],)
                assert all(math.isclose(a, b, abs_tol=1e-12) for a, b in zip(values, expected[artifact])), (name, task['task'], artifact, values)
                raw = tuple(chain['metrics'][key] for key in ('time', 'accuracy', 'cost'))
                assert all(math.isclose(a, b, abs_tol=1e-12) for a, b in zip(raw, RAW[artifact]))
                if chain['id'] in report['network']['chains']:
                    selected[task['task']] = artifact
        assert selected == {'T1': 'A1', 'T2': 'A3', 'T3': 'A2'}, selected
        assert math.isclose(report['network']['score'], 17 / 30, abs_tol=1e-12)
        assert report['network_search']['optimality'] == 'proven'
        if baseline is None:
            baseline = report
        else:
            assert report['network'] == baseline['network']
            assert report['tasks'] == baseline['tasks']
        if method == 'exhaustive':
            assert report['network_search']['evaluated'] == 12
            assert report['network_search']['feasible'] == 3
        results.append({'case': name, 'equal_metric_score': equal_score, 'selected': selected,
                        'score': report['network']['score'], 'search': report['network_search']})
    summary = {'verification': 'passed', 'input': str(INPUT), 'output': str(output),
               'all_metric_ranges_positive': True, 'manual_normalized_scores': EXPECTED, 'cases': results}
    (output / 'verification.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
