"""Read-only, evidence-bound candidate projection of a selected formation network.

No dependency approval, SE generation, scoring, scheduling or parameter fitting.
Run: python -B -m fdna.formation_source --source DIR --output NEW_DIR
"""
import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import zipfile

from .capability_state_bridge import node_id
from .structure import digest

VERSION = 'formation-fdna-candidates-1.0'
POLICY = dict(id='relay-as-channel-condition', version='1.0',
              communication_degradation=False, independent_relay_se=False,
              condition='recorded communication paths satisfy execution prerequisites',
              capacity_effect='unchanged_within_all_capacity_constraints')
MAX_ENTRY = 192 * 1024 * 1024


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _pairs(pairs):
    # The decoder supplies a list of string-key pairs. C-level construction
    # retains insertion order; a count mismatch takes the historical error path
    # so the first duplicate and its error message remain unchanged.
    result = dict(pairs)
    if len(result) == len(pairs):
        return result
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key: ' + key)
        result[key] = value
    return result


def parse(raw):
    return json.loads(raw, object_pairs_hook=_pairs,
                      parse_constant=lambda x: require(False, 'nonfinite JSON: ' + x))


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def within(root, relative):
    path = (root / relative.replace('\\', '/')).resolve()
    require(path.is_relative_to(root.resolve()), 'source path escapes root')
    return path


def load_bundle(source, workspace, progress=lambda _: None, *, selected_record_sink=None):
    """Read bounded native entries one target at a time; retain selected evidence only."""
    source, workspace = Path(source).resolve(), Path(workspace).resolve()
    files = []
    manifest = parse((source / 'publication_manifest.json').read_bytes())['files']

    def read(relative):
        path = within(source, relative)
        actual = file_hash(path)
        require(relative in manifest and actual == manifest[relative]['sha256'],
                'publication hash mismatch: ' + relative)
        files.append(dict(path=relative, sha256=actual, bytes=path.stat().st_size))
        return parse(path.read_bytes())

    net = read('joint/selected_network.json')
    require(net['format_version'] == 'formation-multicap-selected-network-1.0', 'unsupported selected network format')
    chain_export = read('joint/selected_chains.json')
    require(chain_export['format_version'] == 'formation-multicap-selected-chains-1.0', 'unsupported selected chains format')
    chains = chain_export['chains']
    scene = read('joint/resource_scene.json')
    audit = read('joint/capacity_audit.json')
    index = read('index.json')['targets']
    historical = read('integrity_report.json')
    input_hashes, program_hashes = read('input_hashes.json'), read('program_hashes.json')
    declared_scope=None
    if 'input_scope.json' in manifest:
        declared_scope=read('input_scope.json')
        require(isinstance(declared_scope,dict) and isinstance(declared_scope.get('id'),str) and declared_scope['id'].strip()
            and declared_scope['input_hashes_sha256']==file_hash(source/'input_hashes.json'),'input scope binding differs')
    inputs, programs = [], []
    for name, expected in input_hashes.items():
        path = within(workspace, name)
        actual = file_hash(path) if path.is_file() else None
        inputs.append(dict(path=name, expected=expected, actual=actual,
                           status='matched' if actual == expected else 'mismatched'))
    require(all(x['status'] == 'matched' for x in inputs), 'current input hashes differ from historical inputs')
    for name, expected in program_hashes.items():
        path = within(workspace, name)
        actual = file_hash(path) if path.is_file() else None
        programs.append(dict(path=name, expected=expected, actual=actual,
                             status='matched' if actual == expected else 'mismatched'))
    critical = ('capacity_', 'team_execution.py', 'team_verify.py', 'team_optimization_verify.py')
    checked = [x for x in programs if any(k in x['path'] for k in critical)]
    required_verifiers = {'capacity_canonical.py', 'capacity_execution.py', 'capacity_execution_reference.py',
                          'capacity_ledger.py', 'capacity_reference.py', 'team_execution.py',
                          'team_verify.py', 'team_optimization_verify.py'}
    require(required_verifiers <= {Path(x['path'].replace('\\', '/')).name for x in checked},
            'historical verifier hashes incomplete')
    require(all(x['status'] == 'matched' for x in checked), 'capacity verifier version changed')
    selected = net['network']['chains']
    require(selected and len(selected) == len(set(selected)) and set(selected) == set(chains), 'selected chain set mismatch')
    require(len(index) == len(selected) and {r['selected_joint_candidate_id'] for r in index} == set(selected),
            'index selected set mismatch')
    require(len({r['target'] for r in index}) == len(index), 'duplicate target index')
    evidence = {}
    from task_flow.joint_identity import sha
    from task_flow.team_execution import verify_execution
    for row in index:
        target, cid = row['target'], row['selected_joint_candidate_id']
        progress('Reading native evidence: ' + target)
        relative = row['files']['evidence'].replace('\\', '/')
        archive = within(source, relative)
        require(file_hash(archive) == manifest[relative]['sha256'], 'archive hash mismatch: ' + target)
        storage = read(target + '/storage_manifest.json')
        name = 'feasibility/team_report.json'
        with zipfile.ZipFile(archive) as z:
            require(len(z.namelist()) == len(set(z.namelist())), 'duplicate archive entries')
            info = z.getinfo(name)
            require(info.file_size <= MAX_ENTRY, 'native report exceeds bounded read limit')
            raw = z.read(name)
        entry_hash = hashlib.sha256(raw).hexdigest()
        require(entry_hash == storage['original_entries'][name]['sha256'], 'native entry hash mismatch')
        index_name = target + '/selected_native_record.json'
        if index_name in manifest and selected_record_sink is None:
            index_bytes = within(source, index_name).read_bytes()
            row_manifest = manifest[index_name]
            require(len(index_bytes) == row_manifest['bytes']
                    and hashlib.sha256(index_bytes).hexdigest() == row_manifest['sha256'],
                    'selected native record publication mismatch: ' + target)
            record = parse(index_bytes)
            require(record['binding'] == dict(target=target, candidate_id=cid,
                    archive_sha256=manifest[relative]['sha256'], report_sha256=entry_hash),
                    'selected native record source mismatch: ' + target)
            report = record['report']
        else:
            report = parse(raw)
        del raw
        require(sha(report['input_snapshot']) == report['input_hash'], 'native input hash mismatch')
        # Compare actual current inputs with native snapshots, not only manifests.
        job_paths = [name for name in input_hashes if name.replace('\\', '/').endswith('/' + target + '/jobs.json')]
        require(len(job_paths) == 1, 'cannot locate unique bound jobs input for ' + target)
        input_dir = within(workspace, job_paths[0]).parent
        jobs_manifest = parse((input_dir / 'jobs.json').read_bytes())
        actual_jobs = [dict(task_id=j['task_id'],
                            catalog=parse(within(input_dir, j['catalog_file']).read_bytes()),
                            request=parse(within(input_dir, j['request_file']).read_bytes()))
                       for j in jobs_manifest['jobs']]
        require(actual_jobs == report['input_snapshot']['jobs'], 'native expanded jobs differ from actual inputs')
        for key in ('scene', 'mapping', 'config'):
            require(parse((input_dir / (key + '.json')).read_bytes()) == report['input_snapshot'][key],
                    'native snapshot differs from actual input: ' + target + '/' + key)
        native, exported = report['candidates'][cid], chains[cid]
        require(exported.get('id') == cid and exported['candidate_id'] == cid, 'chain identity mismatch')
        for key in ('task', 'flow_id', 'execution', 'start_s', 'end_s', 'resource_feasibility'):
            require(native[key] == exported[key], 'selected native fact mismatch: ' + key)
        require(all(exported['plan'].get(k) == v for k, v in native['plan'].items()), 'selected native plan mismatch')
        analyses = [a for a in report['analyses'] if cid in a['candidate_ids']]
        require(len(analyses) == 1, 'selected candidate lacks unique analysis')
        analysis = analyses[0]
        require(analysis['owl_reasoning']['status'] == 'passed', 'selected reasoning not passed')
        doc, config = analysis['design_input'], report['input_snapshot']['config']
        # Shared scene must preserve the native resources and occupancy semantics.
        for key in ('artifacts', 'resource_groups', 'policies'):
            require(doc[key] == scene[key], 'shared resource scene differs: ' + key)
        task = next(t for t in doc['tasks'] if t['id'] == native['task'])
        base_task = next(t for t in report['input_snapshot']['scene']['tasks'] if t['id'] == task['id'])
        require(base_task['target'] == target, 'indexed target does not match selected native task')
        require(base_task in scene['tasks'], 'shared scene task differs')
        compiled_task = deepcopy(base_task)
        compiled_task['attributes']['bridge_task_id'] = base_task['id']
        require(task == compiled_task, 'compiled task differs beyond declared bridge task identity')
        templates = doc['knowledge']['sequences_inline']['templates']
        require(len(templates) == 1, 'selected native tuple must have one unambiguous template')
        template = templates[0]
        verify_execution(native, task, template, doc, config, report['context']['communication_model'])
        if selected_record_sink is not None:
            selected = {key: report[key] for key in ('input_snapshot', 'input_hash', 'context')}
            selected.update(candidates={cid: native}, analyses=analyses)
            selected_record_sink(index_name, dict(
                binding=dict(target=target, candidate_id=cid, archive_sha256=manifest[relative]['sha256'],
                             report_sha256=entry_hash),
                report=selected))
        evidence[cid] = dict(analysis=deepcopy(analysis), native=deepcopy(native),
                             source=dict(archive=relative, entry=name, sha256=entry_hash,
                                         input_hash=report['input_hash'], candidate_id=cid),
                             execution_reverified=True)
        files.append(dict(path=relative, sha256=manifest[relative]['sha256'],
                          entry=name, entry_sha256=entry_hash, entry_bytes=info.file_size))
        del report, analysis, doc, native
    return dict(network=net, chains=chains, scene=scene, evidence=evidence,
                historical_audit=audit, historical_integrity=historical, files=files,
                input_checks=inputs, verifier_checks=programs,declared_input_scope=declared_scope)


def capacity_binding(bundle):
    from task_flow.capacity_execution import reference_attachment, validate_policy
    from task_flow.capacity_reference import reconstruct, reference_evaluate
    scene = bundle['scene']
    validate_policy(scene)
    works, demands, attachments = [], [], []
    for cid, chain in sorted(bundle['chains'].items()):
        expected = reference_attachment(chain['task'], chain['plan']['steps'], chain['execution'], scene)
        require(expected == chain['execution']['capacity_ledger'], 'capacity ledger binding mismatch: ' + cid)
        works.extend(expected['works'])
        attachments.append(dict(chain_id=cid, binding_hash=expected['binding_hash'],
                                ledger_hash=expected['ledger_hash'], policy_hash=expected['policy_hash'],
                                capacity_config_hash=expected['capacity_config_hash']))
    config = scene['policies']['multi_role_capacity']
    demands = reconstruct(config['resources'], works, config['rules'])
    result = reference_evaluate(config['resources'], works, demands)
    require(result == bundle['historical_audit'], 'historical joint capacity result differs from independent reconstruction')
    require(result['feasible'], 'selected network is not capacity feasible')
    return dict(historical_status='passed' if bundle['historical_audit']['feasible'] else 'failed',
                current_object_match='matched', independent_recheck='passed',
                formal_fdna_acceptance='pending', occupancy_policy=config['occupancy_policy'],
                capacity_format=config['format_version'], config_content_sha256=digest(config),
                selected_content_sha256=digest(bundle['chains']),
                audit_content_sha256=digest(result), selected_chain_ids=sorted(bundle['chains']),
                attachments=attachments, works=len(works), demands=len(demands),
                input_checks=bundle['input_checks'], verifier_checks=bundle['verifier_checks'])


def consumer_verification(bundle, source, consumer):
    """Record this actual load/reconstruction, separately from historical fields."""
    source=Path(source).resolve()
    require(isinstance(bundle['historical_integrity'],dict),'source integrity record must be an object')
    return dict(format_version='formation-source-consumer-verification-1.0',status='passed',consumer=consumer,
        checks=['load_bundle_current_inputs_and_verifiers','selected_native_execution_reconstruction',
                'capacity_binding_independent_joint_reconstruction'],
        source_publication_sha256=file_hash(source/'publication_manifest.json'),
        internal_integrity_record=dict(path='integrity_report.json',sha256=file_hash(source/'integrity_report.json'),
            recorded_status=bundle['historical_integrity'].get('status','not_recorded'),
            interpretation='Retained producer/historical record; not the result of this consumer check'),
        selected_chain_ids=sorted(bundle['chains']),input_checks=bundle['input_checks'],verifier_checks=bundle['verifier_checks'],
        verifier_implementation_sha256=file_hash(Path(__file__)),
        scope='Current native source, execution and capacity checks only; dependency approval and fresh OWL are separate')


def extract_facts(bundle, scenario):
    artifacts = {a['id']: a for a in bundle['scene']['artifacts']}
    stages, messages, issues = [], [], []
    for cid, chain in sorted(bundle['chains'].items()):
        evidence = bundle['evidence'][cid]
        analysis = evidence['analysis']
        inferred = analysis['ontology_inference']['relations']['capabilities']
        for step in chain['plan']['steps']:
            ref = dict(chain_id=cid, task_id=chain['task'], activity_id=step['activity'],
                       step_id=step['step_instance_id'], source=evidence['source'])
            row = dict(**ref, role=step['role'], members=step['members'], capabilities=[], status='complete')
            try:
                native_stage = next(s for s in analysis['stages'] if s['step']['id'] == ref['step_id'])
                caps = step['required_capabilities']
                require(caps and len(caps) == len(set(caps)) and caps == native_stage['required_capabilities'], 'missing/conflicting capability requirements')
                require(set(step['capability_assignments']) == set(caps), 'capability assignment coverage mismatch')
                for cap in caps:
                    require(re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', cap), 'capability must be canonical URI')
                    alias = step['capability_assignments'][cap]
                    require(alias in step['members'], 'capability provider outside stage')
                    art = artifacts[alias]
                    uid = art['attributes']['physical_id']
                    require(uid and art['role'] == step['role'], 'missing/conflicting physical identity or role')
                    contributions = [r for r in native_stage['contributions'] if r['artifact'] == alias]
                    require(len(contributions) == 1, 'nonunique capability contribution')
                    contribution = contributions[0]
                    require(contribution['capabilities'].get(cap) == 'pass' and cap in inferred.get(alias, [])
                            and contribution['common_status'] == 'pass' and not contribution['blocking_issue_ids'],
                            'capability lacks passed ontology selection evidence')
                    row['capabilities'].append(dict(capability_uri=cap, artifact_id=alias, physical_id=uid,
                        node_id=node_id(scenario, uid, cap), ontology_evidence=deepcopy(contribution['ontology_evidence'])))
            except (KeyError, StopIteration, ValueError, TypeError) as exc:
                row['status'] = 'incomplete'
                row['capabilities'] = []
                issues.append(dict(code='STAGE_EVIDENCE', chain_id=cid, step_id=ref['step_id'], reason=str(exc)))
            stages.append(row)
        for index, message in enumerate(chain['execution']['messages']):
            row = dict(chain_id=cid, task_id=chain['task'], message_index=index,
                       execution=deepcopy(message), source=evidence['source'], classification='unknown_or_conflicting')
            try:
                route = message['route']
                require(isinstance(route['via'], list) and route.get('source_refs'), 'missing explicit path/provenance')
                aliases = [message['from_member'], *route['via'], message['to_member']]
                require(len(aliases) == len(set(aliases)), 'repeated path alias')
                owners = [artifacts[a]['attributes']['physical_id'] for a in aliases]
                require(all(owners), 'missing path physical identity')
                require(all(bundle['scene']['policies']['multi_role_capacity']['role_codes'][a] == 'C'
                            for a in route['via']), 'relay has non-C role')
                row.update(path=aliases, physical_path=owners,
                           classification='relayed' if route['via'] else 'internal_handoff' if owners[0] == owners[-1] else 'direct')
            except (KeyError, ValueError, TypeError) as exc:
                issues.append(dict(code='PATH_EVIDENCE', chain_id=cid, message_index=index, reason=str(exc)))
            messages.append(row)
    return dict(stages=stages, communications=messages, issues=issues)


def candidate_graph(facts, scenario):
    nodes, edges, issues = {}, {}, []
    for stage in facts['stages']:
        if stage['status'] != 'complete':
            continue
        for cap in stage['capabilities']:
            key = cap['node_id']
            identity = [scenario, cap['physical_id'], cap['capability_uri']]
            if key in nodes and nodes[key]['identity'] != identity:
                issues.append(dict(code='NODE_ID_COLLISION', node_id=key))
                continue
            nodes.setdefault(key, dict(id=key, identity=identity, scenario=scenario,
                                      physical_id=cap['physical_id'], capability_uri=cap['capability_uri'], review_status='pending',
                                      metric_definition_status='pending', references=[]))
            nodes[key]['references'].append(dict(chain_id=stage['chain_id'], task_id=stage['task_id'],
                step_id=stage['step_id'], activity_id=stage['activity_id'], role=stage['role'], artifact_id=cap['artifact_id']))
    for message in facts['communications']:
        if message['classification'] == 'unknown_or_conflicting':
            continue
        execution = message['execution']
        index = execution['stage_index']
        own = [s for s in facts['stages'] if s['chain_id'] == message['chain_id']]
        if not isinstance(index, int) or not 0 < index < len(own):
            issues.append(dict(code='MESSAGE_STAGE', chain_id=message['chain_id'], message_index=message['message_index']))
            continue
        left, right = own[index-1], own[index]
        if (left['status'], right['status']) != ('complete', 'complete'):
            continue
        feeders = [c for c in left['capabilities'] if c['artifact_id'] == execution['from_member']]
        receivers = [c for c in right['capabilities'] if c['artifact_id'] == execution['to_member']]
        if not feeders or not receivers:
            issues.append(dict(code='MESSAGE_STAGE_ENDPOINT', chain_id=message['chain_id'], message_index=message['message_index']))
        for a in feeders:
            for b in receivers:
                key = a['node_id'], b['node_id']
                edge = edges.setdefault(key, dict(feeder=key[0], receiver=key[1], review_status='pending',
                    evidence_kind='execution_order_and_verified_communication_candidate',
                    rationale='Capability supply semantics require review; physical path is not a direct dependency proof.', references=[]))
                edge['references'].append(dict(chain_id=message['chain_id'], task_id=message['task_id'],
                    from_step=left['step_id'], to_step=right['step_id'], message_index=message['message_index'],
                    classification=message['classification'], path=message['path'], physical_path=message['physical_path'],
                    source=message['source']))
    pairs = list(edges)
    self_loops = [a for a,b in pairs if a == b]
    incoming = Counter(b for a,b in pairs)
    ready = [n for n in nodes if not incoming[n]]
    count = 0
    while ready:
        n = ready.pop(); count += 1
        for a,b in pairs:
            if a == n:
                incoming[b] -= 1
                if incoming[b] == 0:
                    ready.append(b)
    return dict(scenario=scenario, nodes=sorted(nodes.values(), key=lambda n:n['id']),
                edges=[edges[k] for k in sorted(edges)], issues=issues,
                self_loops=self_loops, has_directed_cycle=count != len(nodes),
                review_status='pending', relay_policy=POLICY)


def run(source, workspace, scenario='formation-selected-network', progress=lambda _: None, route_mode='auto', *, production_fast=False):
    require(isinstance(scenario, str) and scenario.strip(), 'scenario is required')
    result = dict(format_version=VERSION, scope='candidate_projection_only', scenario=scenario,
                  relay_policy=deepcopy(POLICY), route_mode=route_mode, status='blocked', issues=[], checkpoints={},
                  implementation_hashes={name: file_hash(Path(__file__).with_name(name)) for name in
                                         ('formation_source.py', 'formation_source_verify.py', 'capability_state_bridge.py', 'structure.py')},
                  boundaries=dict(fresh_owl_reasoning=False, official_se_generated=False,
                                  parameters_fitted=False, dependencies_approved=False))
    try:
        require(route_mode in ('auto', 'require_no_relay', 'require_relay_present'), 'unsupported route mode')
        if production_fast:
            parent=Path(source).resolve().parent
            receipt=parse((parent/'source_acceptance.json').read_bytes())
            require(receipt['status']=='passed' and receipt['consumer']=='source_package_outer_acceptance'
                    and receipt['source_publication_sha256']==file_hash(Path(source)/'publication_manifest.json'),
                    'acceptance publication binding changed')
            raw=(parent/'accepted_projection_input.json').read_bytes()
            require(hashlib.sha256(raw).hexdigest()==receipt['accepted_input_sha256'],'accepted record changed')
            accepted=parse(raw)
            bundle=accepted['bundle']
            for entry in bundle['input_checks'] + bundle['verifier_checks']:
                if entry['status']=='matched':
                    require(file_hash(within(workspace,entry['path']))==entry['actual'],'workspace changed')
            require(sorted(bundle['chains'])==receipt['selected_chain_ids'],'selected chain binding changed')
            result['sources'] = bundle['files']
            result['capacity_binding'] = accepted['capacity']
            result['input_scope']=(bundle.get('declared_input_scope') or {}).get('id')
            result['source_consumer_verification'] = consumer_verification(bundle,source,'capability_facts')
            result['source_consumer_verification'].update(status='reused', scope='Reuse same-run accepted execution and capacity; no fresh native replay',
                checks=['accepted_subset_digest','current_inputs_and_programs','source_publication_binding'])
        else:
            bundle = load_bundle(source, workspace, progress)
            result['sources'] = bundle['files']
            result['capacity_binding'] = capacity_binding(bundle)
            result['input_scope']=(bundle.get('declared_input_scope') or {}).get('id')
            result['source_consumer_verification'] = consumer_verification(bundle,source,'capability_facts')
        result['checkpoints']['source_validated'] = True
        facts = extract_facts(bundle, scenario)
        classes = Counter(m['classification'] for m in facts['communications'])
        if ((route_mode == 'require_no_relay' and classes['relayed']) or
            (route_mode == 'require_relay_present' and not classes['relayed'])):
            facts['issues'].append(dict(code='ROUTE_MODE_MISMATCH', reason='input routes do not satisfy explicit mode'))
        graph = candidate_graph(facts, scenario)
        result.update(facts=facts, candidate_graph=graph)
        result['issues'] = facts['issues'] + graph['issues']
        result['checkpoints'].update(facts_extracted=not facts['issues'], candidate_graph_generated=True,
                                     graph_review_pending=True, graph_approved=False, fdna_compilable=False)
        from .formation_source_verify import verify_projection
        result['independent_verification'] = (
            dict(status='skipped', scope='production_fast: no independent projection replay')
            if production_fast else verify_projection(bundle, result))
        result['independent_verification']['capacity_reference_recheck'] = result['capacity_binding']['independent_recheck']
        result['independent_verification']['current_capacity_object_match'] = result['capacity_binding']['current_object_match']
        blocked = (result['issues'] or graph['self_loops'] or graph['has_directed_cycle'] or
                   result['independent_verification']['status'] != ('skipped' if production_fast else 'passed'))
        result['status'] = 'blocked' if blocked else 'candidate_graph_review_pending'
        result['counts'] = dict(tasks=len({c['task'] for c in bundle['chains'].values()}),
            chains=len(bundle['chains']), stages=len(facts['stages']),
            communication_classes=dict(Counter(m['classification'] for m in facts['communications'])),
            candidate_nodes=len(graph['nodes']), candidate_edges=len(graph['edges']))
    except (ValueError, KeyError, OSError, TypeError, StopIteration, zipfile.BadZipFile) as exc:
        result['issues'].append(dict(code='SOURCE_OR_BINDING_BLOCKED', reason=str(exc)))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--workspace', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--scenario', default='formation-selected-network')
    parser.add_argument('--route-mode', choices=('auto', 'require_no_relay', 'require_relay_present'), default='auto')
    parser.add_argument('--production-fast', action='store_true')
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    require(not output.exists() and not output.is_relative_to(source) and not source.is_relative_to(output),
            'output must be new and separate from source')
    result = run(source, args.workspace, args.scenario, progress=lambda s: print(s, flush=True), route_mode=args.route_mode, production_fast=args.production_fast)
    output.mkdir(parents=True, exist_ok=False)
    (output/'projection.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    if 'independent_verification' in result:
        (output/'independent_verification.json').write_text(json.dumps(result['independent_verification'], ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    (output/'summary.md').write_text(
        '# FDNA stage 1: evidence-bound candidate projection\n\n'
        + 'Status: `' + result['status'] + '`\n\n'
        + 'Counts: `' + json.dumps(result.get('counts'), ensure_ascii=False) + '`\n\n'
        + 'See projection.json for source hashes, capacity bindings, raw stage/path evidence, candidates and issues.\n\n'
        + ('Reused accepted execution and capacity. Independent projection skipped. ' if args.production_fast else 'Native execution and capacity were independently reconstructed. ')
        + ' Archived OWL evidence was read; HermiT was not rerun. '
        + 'No dependency approval, SE generation, parameter fitting or numerical FDNA computation was performed.\n', encoding='utf-8')
    print(json.dumps(dict(status=result['status'], counts=result.get('counts'), issues=result['issues']), ensure_ascii=False))
    return 2 if result['status'] == 'blocked' else 0


if __name__ == '__main__':
    raise SystemExit(main())
