"""Phase two: frozen cross-flow team metrics and resource-constrained selection."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from .contracts import require, read_json, read_report_json
from .joint_identity import sha, new_run_id
from .team_verify import verify_teams
from .team_evaluation import POLICY, policy_for, source_binding, raw_metrics, freeze_and_score, scaffold
from .joint_network import optimize, network
from .team_quality_semantics import interpretation

VERSION = 'task-flow-team-optimization-1.1'


def execution_view(chain, raw, scored):
    view = deepcopy(chain)
    view.update(id=chain['candidate_id'], metrics=deepcopy(raw['metrics']), **deepcopy(scored))
    roles = {s['role'] for s in chain['plan']['steps']}
    view['plan']['members'] = {r: sorted({m for s in chain['plan']['steps'] if s['role'] == r for m in s['members']}) for r in roles}
    if 'execution' in chain:
        view['plan']['members']['relay'] = sorted({n for m in chain['execution']['messages'] for n in m['route']['via']})
    return view


def run_team_optimization(source, registry=None, *, weights=None, max_network_nodes=None, source_verifier=None,
                          production_fast=False):
    # Trusted in-process policy, never a serialized `passed` flag. Standalone
    # callers retain fresh verification unless they explicitly supply a verifier.
    source, registry = deepcopy(source), deepcopy(registry)
    check = (source_verifier or verify_teams)(source)
    if production_fast:
        require(source_verifier is not None and check['status']=='skipped'
                and check.get('scope')=='production_fast_duplicate_replay',
                'fast scoring requires a bound fast native publication')
    else:
        require(check['status'] == 'passed', 'source team feasibility verification failed: ' + check.get('reason', ''))
    from .primary_standby import enabled as primary_mode, static_roles
    primary = primary_mode(source['input_snapshot']['config'])
    if registry is None:
        require(primary, 'explicit metric registry is required outside primary_standby mode')
        from .team_evaluation import _generated_metrics
        registry, (raw, missing) = _generated_metrics(source)
    else:
        raw, missing = raw_metrics(source, registry)
    scene = deepcopy(source['input_snapshot']['scene'])
    if weights is None:
        weights = deepcopy(scene['weights'])
    else:
        weights = deepcopy(weights)
    if max_network_nodes is not None:
        require(type(max_network_nodes) is int and 1 <= max_network_nodes <= 1000000, 'invalid scored-network node budget')
        scene['policies']['max_network_search_nodes'] = max_network_nodes
    result = dict(format_version=VERSION, mode='complementary_team_v1', run_id=new_run_id(),
                  status='blocked', policy=policy_for(source), domain_validity='pending', execution_confirmed=False,
                  optimality='not_run', optimality_scope='generated_candidate_set_only',
                  global_optimality='not_proven', selected_candidate_ids=[], network=None,
                  source_report=source, source_verification=check, registry=registry,
                  source_binding=source_binding(source), weights=weights, search_scene=scene,
                  registry_hash=sha(registry), source_candidate_search_complete=source['candidate_search_complete'],
                  source_network_search_complete=source['network_search_complete'],
                  supported_exports=['json', 'markdown'], blocked_reasons=[])
    if 'execution' in source['input_snapshot']['config']:
        result['format_version'] = 'task-flow-team-optimization-1.2'
    if primary:
        result.update(format_version='task-flow-team-optimization-1.3', organization_mode='primary_standby')
    result['quality_interpretation'] = interpretation(source, registry)
    if missing:
        result['blocked_reasons'] = missing
        return result
    if any(not any(c['task'] == j['task_id'] for c in source['candidates'].values()) for j in source['input_snapshot']['jobs']):
        result['blocked_reasons'] = [dict(reason='source_has_empty_task_candidate_pool')]
        return result
    evaluation = freeze_and_score(source, raw, weights)
    evaluation['registry_hash'] = sha(registry)
    evaluation['evaluation_context_hash'] = sha({k:v for k,v in evaluation.items() if k not in ('evaluation_context_hash', 'candidates')})
    result.update(raw_metrics=raw, evaluation=evaluation)
    groups = [[execution_view(source['candidates'][cid], raw[cid], evaluation['candidates'][cid]) for cid in pool['candidate_ids']]
              for pool in evaluation['pools']]
    best, stats = optimize(groups, scene, source['input_snapshot']['mapping'])
    result['network_search'] = stats
    result['optimality'] = ('candidate_set_optimum' if best is not None else 'candidate_set_infeasible') if stats['optimality'] in ('proven', 'proven_infeasible') else 'not_proven'
    if best is None:
        result['status'] = 'no_feasible_network' if stats['optimality'] == 'proven_infeasible' else 'undetermined'
    else:
        _, chosen, score, _ = best
        result.update(status='selected' if stats['optimality'] == 'proven' else 'feasible',
                      selected_candidate_ids=[c['id'] for c in chosen], network=network(chosen, score, scene))
        if primary:
            result['primary_standby'] = static_roles(result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--source-report', type=Path)
    inputs.add_argument('--normal-report', type=Path)
    parser.add_argument('--failure-event', type=Path)
    parser.add_argument('--recovery-policy', type=Path)
    parser.add_argument('--metrics', type=Path)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--max-network-nodes', type=int)
    parser.add_argument('--input-profile', choices=['strict', 'minimal'], default='strict')
    parser.add_argument('--data-origin', choices=['synthetic_simulation', 'expert_assumption', 'real_observational', 'mixed'])
    parser.add_argument('--generator-version')
    args = parser.parse_args(argv)
    require(not args.output_dir.exists(), 'output directory already exists')
    if args.normal_report is not None:
        require(args.failure_event is not None and args.recovery_policy is not None,
                'recovery requires --failure-event and --recovery-policy')
        require(args.metrics is None and args.max_network_nodes is None and args.input_profile == 'strict'
                and args.data_origin is None and args.generator_version is None,
                'normal optimization options cannot be used for recovery')
        from .failure_recovery import run_failure_recovery, summary_lines
        from .failure_recovery_verify import verify_failure_recovery
        result = run_failure_recovery(read_report_json(args.normal_report),
            read_json(args.failure_event, allow_finite_floats=True),
            read_json(args.recovery_policy, allow_finite_floats=True))
        result['independent_verification'] = verify_failure_recovery(result)
        require(result['independent_verification']['status'] == 'passed', 'recovery verification failed')
        args.output_dir.mkdir(parents=True)
        (args.output_dir/'failure_recovery.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        (args.output_dir/'recovery_summary.md').write_text('\n'.join(summary_lines(result)), encoding='utf-8')
        print(json.dumps(dict(status=result['status'], optimality=result['optimality'],
                              selected_plan_id=result['selected_plan_id']), ensure_ascii=False))
        return 0
    require(args.failure_event is None and args.recovery_policy is None, 'failure inputs require --normal-report')
    source = read_report_json(args.source_report)
    require(args.metrics is not None or args.input_profile == 'strict', 'minimal metric profile requires metrics input')
    if args.input_profile == 'strict':
        require(args.data_origin is None and args.generator_version is None, 'metadata convenience options require minimal profile')
    from .primary_standby import enabled as primary_mode
    primary = primary_mode(source['input_snapshot']['config'])
    if args.metrics is None and not primary:
        check = verify_teams(source)
        require(check['status'] == 'passed', 'source team report failed verification')
        registry = scaffold(source)
        args.output_dir.mkdir(parents=True)
        (args.output_dir/'metrics-to-fill.json').write_text(json.dumps(registry, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print('Generated metric/provenance scaffold; explicit group quality is still required; no scores or optimum produced.'
              if 'execution' in source['input_snapshot']['config'] else
              'Generated empty metric/provenance scaffold; no scores or optimum produced.')
        return 0
    registry = read_json(args.metrics, allow_finite_floats=True) if args.metrics is not None else scaffold(source)
    profile_report = None
    if args.input_profile == 'minimal':
        from .input_profile import normalize_metrics
        registry, profile_report = normalize_metrics(source, registry,
            data_origin=args.data_origin, generator_version=args.generator_version)
    result = run_team_optimization(source, registry, max_network_nodes=args.max_network_nodes)
    from .team_optimization_verify import verify_team_optimization
    result['independent_verification'] = verify_team_optimization(result)
    require(result['independent_verification']['status'] == 'passed', 'independent scored-team verification failed')
    args.output_dir.mkdir(parents=True)
    (args.output_dir/'team_optimization.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    if primary:
        (args.output_dir/'member-metrics.json').write_text(json.dumps(registry, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    if profile_report is not None:
        from .design_bridge import _write_input_profile
        _write_input_profile(args.output_dir, profile_report)
    lines = [
        '# Normal primary network with static standby information' if primary else
        '# Complementary-team optimization under declared execution policy', '',
        'Quality metric: 串行乘积质量指标 (not an actual task success probability).',
        'Adding a factor in [0,1] cannot raise this index; later correction benefits are not modeled.',
        f"Status: {result['status']}; optimality: {result['optimality']}",
        'Scope: generated candidate set only; domain validity remains pending.',
        f"Selected: {result['selected_candidate_ids']}", f"Network: {result['network']}",
        f"Blocked: {result['blocked_reasons']}",
        'Static standby is supplementary only; no failover or simultaneous-failure guarantee.' if primary else '', '']
    if primary:
        from .primary_standby import summary_lines
        lines += summary_lines(result)
    (args.output_dir/'summary.md').write_text('\n'.join(lines), encoding='utf-8')
    print(json.dumps(dict(status=result['status'], optimality=result['optimality'], network=result['network'],
                          quality_interpretation=result['quality_interpretation'],
                          independent_verification=result['independent_verification']), ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
