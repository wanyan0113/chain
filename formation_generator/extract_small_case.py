"""Extract an original-valued 15-aircraft / 3-target integration case."""
import copy
import itertools
import json
from pathlib import Path

import numpy as np

from load_data import load_problem
from kc.chain import Plan, violations


def main():
    root = Path(__file__).resolve().parent
    source = root / 'selected_15_targets/network_n500_t15_seed770000.json'
    original = json.loads(source.read_text(encoding='utf-8'))
    fleet = {'预警机': 1, '侦察机': 1, '中继无人机': 2, '战斗机': 3,
             '无人侦察机': 3, '察打一体无人机': 2, '巡航导弹': 3}
    rng = np.random.default_rng(20261129)
    out = root / 'selected_small_case'
    out.mkdir(exist_ok=True)
    path = out / 'network_n15_t3_seed770000.json'
    for attempt in range(1000):
        indices = sorted(int(i) for kind, count in fleet.items()
                         for i in rng.choice([i for i, u in enumerate(original['units'])
                                              if u['label'].split('#')[0] == kind], count, replace=False))
        units = [original['units'][i] for i in indices]
        layers = {k: [u['nodes'][k] for u in units if k in u['nodes']] for k in 'RDAC'}
        ix = {k: [original['layers'][k].index(n) for n in layers[k]] for k in 'RDAC'}
        old_x = original['layers']['R'] + original['layers']['D'] + original['layers']['A']
        x = layers['R'] + layers['D'] + layers['A']
        comm = np.asarray(original['comm'])[np.ix_([old_x.index(n) for n in x], ix['C'])]
        # Require an actual retained relay for every R/D/A node; do not rely on
        # the legacy non-strict distance fallback for disconnected nodes.
        if not comm.any(axis=1).all():
            continue
        cmd = np.asarray(original['cmd'])[np.ix_(ix['A'], ix['D'])]
        valid = {}
        for ti, target in enumerate(original['layers']['T']):
            dm = original['problem']['demands'][target]
            if dm['RT'] > original['problem']['max_RT'] or dm['AF'] > original['problem']['max_AF']:
                continue
            rings = [(r, d, a) for r, d, a in itertools.product(layers['R'], layers['D'], layers['A'])
                     if original['recon'][ti][original['layers']['R'].index(r)] > 0
                     and original['strike'][ti][original['layers']['A'].index(a)] > 0
                     and cmd[layers['A'].index(a), layers['D'].index(d)] > 0
                     and dm['IC'] / original['caps'][d] <= original['problem']['max_DT']]
            if rings:
                valid[ti] = rings
        if len(valid) >= 3:
            # Cover low, middle and high total demand among viable targets.
            ranked = sorted(valid, key=lambda i: sum(original['problem']['demands'][original['layers']['T'][i]].values()))
            chosen = sorted([ranked[0], ranked[len(ranked)//2], ranked[-1]])
            break
    else:
        raise RuntimeError('No connected small case found')
    result = copy.deepcopy(original)
    result['units'] = units
    names = [original['layers']['T'][i] for i in chosen]
    result['layers'] = {**layers, 'T': names}
    nodes = {n for u in units for n in u['nodes'].values()}
    result['node_order'] = [n for n in original['node_order'] if n in nodes]
    for key in ('caps', 'node_type'):
        result[key] = {n: v for n, v in original[key].items() if n in nodes}
    result['pos_own'] = [original['pos_own'][i] for i, n in enumerate(original['node_order']) if n in nodes]
    result['pos_target'] = [original['pos_target'][i] for i in chosen]
    for key, layer in (('recon', 'R'), ('strike', 'A')):
        result[key] = np.asarray(original[key])[np.ix_(chosen, ix[layer])].tolist()
    result['cmd'] = cmd.tolist()
    result['comm'] = comm.tolist()
    assert not original['params'], 'Nonempty equipment parameters need explicit slicing'
    result['task_demands'] = {t: original['task_demands'][t] for t in names}
    result['problem']['demands'] = {t: original['problem']['demands'][t] for t in names}
    result['metadata'].update(n_units=15, n_targets=3)
    result['metadata']['subset'] = dict(
        source_file=str(source.relative_to(root)), original_source_file='data/network_n500_seed770000.json',
        selection_seed=20261129, attempts=attempt+1, selected_unit_uids=[u['uid'] for u in units],
        selected_targets=names, fleet_counts=fleet,
        method='First seeded fleet sample with every R/D/A node having a retained relay and >=3 targets with resource-valid rings; low/median/high total demand targets.',
        original_values_preserved=True,
        repair_count_note='Inherited source generation repair_count; no repairs or new edges applied to subset.')
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
    prob = load_problem(path)
    selected_nodes, resources, witnesses = [], [], []
    for i, ti in enumerate(chosen):
        ring = valid[ti][0]
        assert prob.ring_ok(i, *ring)
        assert prob.net.comm_dist(ring[0], ring[1], strict=True) <= prob.rd_max_d
        assert prob.net.comm_dist(ring[1], ring[2], strict=True) <= prob.da_max_d
        dm = prob.demands[names[i]]
        selected_nodes.extend((n,) for n in ring)
        resources.extend([(dm['RT'],), (prob.decision_time(ring[1], i),), (dm['AF'],)])
        witnesses.append(dict(target=names[i], R=ring[0], D=ring[1], A=ring[2],
                              resource_valid_ring_count=len(valid[ti])))
    plan = Plan(tuple(range(1, 10)), tuple(selected_nodes), tuple(resources))
    errors = violations(prob, plan)
    assert not errors, errors
    validation = dict(targets=len(prob.targets), tasks=len(prob.tasks), units=len(prob.net.units),
                      shapes={k:list(getattr(prob.net,k).shape) for k in ('recon','cmd','strike','comm')},
                      witness_rings=witnesses, witness_plan=dict(M=plan.M,nodes=plan.nodes,res=plan.res),
                      kc_violations=errors, strict_retained_relay_check=True,
                      scope='Feasible under existing kc.chain constraints only; not design/task_flow integration or schedule/capacity validation.')
    (out / 'validation.json').write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(validation, ensure_ascii=False, indent=2))
    print('Aircraft:', ', '.join(u['label'] for u in units))


if __name__ == '__main__':
    main()
