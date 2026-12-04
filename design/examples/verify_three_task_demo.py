"""Run the readable three-task scenario through the real CLI and HermiT.

Usage: python -B -m design.examples.verify_three_task_demo
Outputs are local generated artifacts; the checked-in JSON is the source input.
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
INPUT = Path(__file__).with_name('three_task_demo.json')


def main():
    source = json.loads(INPUT.read_text(encoding='utf-8'))
    output = ROOT / 'generated/three_task_demo' / (datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
    results = []

    def run(name, document, expected):
        folder = output / name
        folder.mkdir(parents=True)
        input_path = folder / 'input.json'
        input_path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        captured = io.StringIO()
        with redirect_stdout(captured):
            code = design_cli(['run', str(input_path), '--output-dir', str(folder), '--require-canonical'])
        result = json.loads(captured.getvalue())
        assert result['status'] == expected, (name, result)
        assert code == (0 if expected == 'complete' else 1), (name, code)
        assert result['owl_reasoning']['status'] == 'passed', name
        assert (folder / 'design.ttl').exists() == (expected == 'complete'), name
        if expected == 'complete':
            assert result['rdf_validation']['ERROR'] == result['rdf_validation']['WARN'] == 0, name
        results.append({'case': name, 'status': result['status'], 'owl': result['owl_reasoning']['status'],
                        'optimality': result['network_search'].get('optimality', 'not_run'),
                        'pruned_table10': result['network_search'].get('pruned_table10', 0)})
        return result

    baseline = run('baseline', source, 'complete')
    assert [len(t['chains']) for t in baseline['tasks']] == [2, 1, 1]
    selected = {t['task']: next(c for c in t['chains'] if c['id'] in baseline['network']['chains']) for t in baseline['tasks']}
    assert [selected[t]['artifacts']['manifestation'] for t in ('T1', 'T2', 'T3')] == ['A1', 'A2', 'A3']
    for task, expected_time, expected_cost in [('T1', 5, 5), ('T2', 3, 3), ('T3', 4, 4)]:
        metrics = selected[task]['metrics']
        assert metrics['time'] == expected_time and metrics['cost'] == expected_cost
        assert math.isclose(metrics['accuracy'], .9)
    assert math.isclose(selected['T1']['score'], .15)
    assert math.isclose(baseline['network']['score'], (0.15 + .5 + .5) / 3)
    assert baseline['article_table10']['selected']['status'] == 'pass'

    exhaustive_doc = deepcopy(source)
    exhaustive_doc['policies']['network_search_method'] = 'exhaustive'
    exhaustive = run('exhaustive', exhaustive_doc, 'complete')
    assert exhaustive['network'] == baseline['network']
    assert exhaustive['network_search']['evaluated'] == 2
    assert exhaustive['network_search']['feasible'] == 1

    # Deliberately allow A2 reuse in the engineering constraints: table10 must
    # still reject that prefix independently of capacity and inventory checks.
    isolated = deepcopy(source)
    isolated['artifacts'][3].update(capacity=3, consumable=False, inventory=0)
    isolated_result = run('table10_independent_pruning', isolated, 'complete')
    assert isolated_result['network'] == baseline['network']
    assert isolated_result['network_search']['pruned_table10'] > 0

    for limit in (2, 3):
        limited = deepcopy(source)
        limited['artifacts'][0]['attributes']['max_tracks']['value'] = limit
        failed = run(f'max_tracks_{limit}', limited, 'no_feasible_design')
        assert failed['network'] is None
        assert failed['network_search']['optimality'] == 'proven_infeasible'
        if limit == 2:
            assert failed['network_search']['pruned_table10'] > 0

    unknown = deepcopy(source)
    unknown['artifacts'][0]['attributes']['max_tracks'] = None
    blocked = run('unknown_max_tracks', unknown, 'blocked')
    assert blocked['network'] is None and blocked['network_search']['optimality'] == 'not_proven'

    missing = deepcopy(source)
    missing['artifacts'][2]['metrics'] = None
    blocked = run('missing_metrics', missing, 'blocked')
    assert blocked['network'] is None

    summary = {'verification': 'passed', 'input': str(INPUT), 'output': str(output),
               'selected': {task: chain['artifacts'] for task, chain in selected.items()},
               'network_score': baseline['network']['score'], 'cases': results}
    (output / 'verification.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
