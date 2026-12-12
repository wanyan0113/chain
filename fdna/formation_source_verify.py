"""Reference projection audit from selected native stages/messages, not extracted facts.

Does not call the production fact extractor or graph builder. Shared identity and
capacity arithmetic are explicit contract primitives, not independent evidence.
"""
from collections import Counter

from .capability_state_bridge import node_id


def verify_projection(bundle, report):
    errors = []
    scene = bundle['scene']
    artifacts = {a['id']: a for a in scene['artifacts']}
    scenario = report['scenario']
    expected_nodes, expected_edges = {}, {}
    stage_keys, message_keys, classes = set(), set(), Counter()
    expected_stage_caps, expected_messages = {}, {}
    expected_stage_sources, expected_ontology = {}, {}
    for cid, evidence in bundle['evidence'].items():
        native = evidence['native']
        analysis = evidence['analysis']
        slots = []
        for step in native['plan']['steps']:
            sid = step['step_instance_id']
            stage_keys.add((cid, sid))
            expected_stage_sources[cid, sid] = evidence['source']
            caps = []
            source_stages = [s for s in analysis['stages'] if s['step']['id'] == sid]
            if len(source_stages) != 1:
                errors.append('nonunique source stage: ' + cid + '/' + sid)
                slots.append({}); continue
            source = source_stages[0]
            for cap, alias in step['capability_assignments'].items():
                try:
                    rows = [r for r in source['contributions'] if r['artifact'] == alias]
                    if (cap not in source['required_capabilities'] or len(rows) != 1 or
                        rows[0]['capabilities'].get(cap) != 'pass' or
                        cap not in analysis['ontology_inference']['relations']['capabilities'].get(alias, [])):
                        errors.append('unverified source capability: ' + alias); continue
                    uid = artifacts[alias]['attributes']['physical_id']
                    n = node_id(scenario, uid, cap)
                    ref = (cid, native['task'], sid, step['activity'], step['role'], alias)
                    expected_nodes.setdefault(n, dict(identity=[scenario, uid, cap], refs=[]))['refs'].append(ref)
                    caps.append((n, alias, uid, cap))
                    expected_ontology[cid, sid, cap, alias] = rows[0]['ontology_evidence']
                except KeyError:
                    errors.append('missing source identity/capability: ' + cid + '/' + sid)
            expected_stage_caps[cid, sid] = sorted(caps)
            by_alias = {}
            for n, alias, uid, cap in caps:
                by_alias.setdefault(alias, []).append(n)
            slots.append(by_alias)
        for i, msg in enumerate(native['execution']['messages']):
            message_keys.add((cid, i))
            try:
                via = msg['route']['via']
                aliases = [msg['from_member']] + via + [msg['to_member']]
                owners = [artifacts[a]['attributes']['physical_id'] for a in aliases]
                kind = 'relayed' if len(via) else 'internal_handoff' if owners[0] == owners[-1] else 'direct'
                classes[kind] += 1
                expected_messages[cid, i] = (kind, aliases, owners, msg, evidence['source'])
                j = msg['stage_index']
                if not 0 < j < len(slots):
                    errors.append('invalid native stage index'); continue
                for a in slots[j-1].get(msg['from_member'], []):
                    for b in slots[j].get(msg['to_member'], []):
                        expected_edges.setdefault((a,b), []).append((cid, native['task'], i,
                            native['plan']['steps'][j-1]['step_instance_id'], native['plan']['steps'][j]['step_instance_id'],
                            kind, tuple(aliases), tuple(owners)))
            except (KeyError, TypeError):
                errors.append('unresolved native communication: ' + cid + '/' + str(i))
    facts = report['facts']
    actual_stages = [(s['chain_id'], s['step_id']) for s in facts['stages']]
    actual_messages = [(s['chain_id'], s['message_index']) for s in facts['communications']]
    if len(actual_stages) != len(stage_keys) or set(actual_stages) != stage_keys:
        errors.append('stage coverage mismatch')
    if len(actual_messages) != len(message_keys) or set(actual_messages) != message_keys:
        errors.append('communication coverage mismatch')
    for stage in facts['stages']:
        caps = sorted((c['node_id'], c['artifact_id'], c['physical_id'], c['capability_uri']) for c in stage['capabilities'])
        if caps != expected_stage_caps.get((stage['chain_id'], stage['step_id'])) or stage['status'] != 'complete':
            errors.append('stage capability evidence mismatch')
        if stage['source'] != expected_stage_sources.get((stage['chain_id'], stage['step_id'])):
            errors.append('stage source mismatch')
        for cap in stage['capabilities']:
            if cap['ontology_evidence'] != expected_ontology.get((stage['chain_id'], stage['step_id'], cap['capability_uri'], cap['artifact_id'])):
                errors.append('stage ontology evidence mismatch')
    for msg in facts['communications']:
        actual = (msg['classification'], msg.get('path'), msg.get('physical_path'), msg['execution'], msg['source'])
        if actual != expected_messages.get((msg['chain_id'], msg['message_index'])):
            errors.append('communication evidence mismatch')
    graph = report['candidate_graph']
    actual_nodes = {}
    for n in graph['nodes']:
        refs = [(r['chain_id'], r['task_id'], r['step_id'], r['activity_id'], r['role'], r['artifact_id']) for r in n['references']]
        if n['id'] in actual_nodes:
            errors.append('duplicate node')
        actual_nodes[n['id']] = dict(identity=n['identity'], refs=refs)
        if n['review_status'] != 'pending' or n['metric_definition_status'] != 'pending' or 'SE' in n:
            errors.append('premature approval/SE')
        if [n.get('scenario'), n.get('physical_id'), n.get('capability_uri')] != n['identity']:
            errors.append('node identity metadata mismatch')
    for collection in (actual_nodes, expected_nodes):
        for node in collection.values():
            node['refs'].sort()
    if actual_nodes != expected_nodes:
        errors.append('candidate nodes differ from native capability assignments')
    actual_edges = {}
    for edge in graph['edges']:
        key = edge['feeder'], edge['receiver']
        if key in actual_edges:
            errors.append('duplicate edge')
        actual_edges[key] = [(r['chain_id'], r['task_id'], r['message_index'], r['from_step'], r['to_step'],
                             r['classification'], tuple(r['path']), tuple(r['physical_path'])) for r in edge['references']]
        if edge['review_status'] != 'pending':
            errors.append('dependency automatically approved')
        for ref in edge['references']:
            if ref['source'] != bundle['evidence'][ref['chain_id']]['source']:
                errors.append('edge source mismatch')
    actual_edges = {k: sorted(v) for k,v in actual_edges.items()}
    expected_edges = {k: sorted(v) for k,v in expected_edges.items()}
    if actual_edges != expected_edges:
        errors.append('candidate edges differ from native stage/message evidence')
    # Independently detect loops and cycles; do not trust the exported flags.
    adjacency = {n: set() for n in expected_nodes}
    for a,b in expected_edges:
        adjacency[a].add(b)
    active, finished = set(), set()
    def cyclic(n):
        if n in active:
            return True
        if n in finished:
            return False
        active.add(n)
        if any(cyclic(b) for b in adjacency[n]):
            return True
        active.remove(n); finished.add(n)
        return False
    cycle = any(cyclic(n) for n in adjacency)
    loops = sorted(a for a,b in expected_edges if a == b)
    if graph['has_directed_cycle'] != cycle or sorted(graph['self_loops']) != loops:
        errors.append('structural diagnostic mismatch')
    return dict(format_version='formation-fdna-reference-audit-1.0',
        status='passed' if not errors else 'failed', errors=errors,
        scope='selected_native_capability_and_communication_projection_not_dependency_approval',
        stages=len(stage_keys), communications=len(message_keys), communication_classes=dict(classes),
        candidate_nodes=len(expected_nodes), candidate_edges=len(expected_edges),
        has_directed_cycle=cycle, self_loops=loops,
        trusted_boundary='bound native reports plus separately reverified execution; OWL is not rerun here')
