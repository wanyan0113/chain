"""Produce declared fitting inputs from this run's topology and frozen samples."""
from copy import deepcopy
from pathlib import Path

from .formation_source import parse, file_hash, require
from .network_workflow import validate_samples
from .workflow_common import dumps, write_bundle


def prepare(structure, samples, output, *, seed=20261212, starts=12, max_nfev=4000):
    structure, samples = Path(structure), Path(samples)
    network = parse((structure / 'network.json').read_bytes())
    rows = parse(samples.read_bytes())
    require(type(seed) is int and 0 <= seed < 2**32, 'invalid fit seed')
    require(type(starts) is int and 2 <= starts <= 64, 'invalid starts')
    require(type(max_nfev) is int and 1 <= max_nfev <= 10000, 'invalid solver budget')
    receivers = sorted({e['receiver'] for e in network['edges']})
    require(receivers, 'empty fitting topology')
    require(all(set(r['node_values']) == set(network['nodes']) == set(r['predictor_values']) for r in rows),
            'incomplete sample node coverage')
    splits = {}
    for row in rows:
        splits.setdefault(row['base_case_id'], set()).add(row['split'])
    require(all(len(v) == 1 for v in splits.values()), 'base case split leakage')
    groups = sorted({r['fit_group'] for r in rows})
    require(groups == ['environment_hard', 'environment_mild', 'normal'], 'fixed protocol environment coverage differs')
    require(all({r['split'] for r in rows if r['fit_group'] == g} == {'train', 'holdout'} for g in groups),
            'each environment requires train and holdout')
    protocol = dict(format_version='formation-fit-protocol-1.0', order=['base', 'free_delta'],
        samples_sha256=file_hash(samples), network_sha256=file_hash(structure / 'network.json'),
        seed=seed, starts=starts, max_nfev=max_nfev, solver='L-BFGS-B', extension_delta_bounds=[-25, 25],
        expected_groups=groups, expected_receivers=receivers, data_fixed=True,
        models_share_samples_and_splits=True, holdout_used_for_optimization=False,
        no_sample_revision_for_fit=True, prediction_business_acceptance='not_assessed_no_confirmed_business_error_threshold')
    files = {'protocol.json': dumps(protocol)}
    for mode in protocol['order']:
        setting = dict(format_version='1.0', id='workflow_' + mode,
            basis='Neutral and fixed-seed random starts; select by training loss only; no generator truth.',
            model='fdna_base_eq1_eq2' if mode == 'base' else 'fdna_additive_delta',
            solver=protocol['solver'], seed=seed, starts=starts, max_nfev=max_nfev,
            delta_policy='excluded_for_base_check' if mode == 'base' else 'per_receiver_bounded')
        if mode == 'free_delta':
            setting['delta_bounds'] = {n: deepcopy(protocol['extension_delta_bounds']) for n in receivers}
            setting['output_policy'] = 'no_clipping'
        config = dict(input_role='clean_predictors_observed_targets', pool_scenarios=False, data_kind='simulated',
            models={mode: setting}, analysis=dict(retained_fractions=[0., .5], max_paths_per_node=100, baseline_policy='first_holdout'))
        require(validate_samples(network, rows, config) == groups, 'fit input group mismatch')
        files[mode + '_config.json'] = dumps(config)
    write_bundle(Path(output), files)
    return protocol
