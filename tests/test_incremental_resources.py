"""Differential resource trajectories; synthetic cases are not formal acceptance."""
from copy import deepcopy
from decimal import getcontext, localcontext
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from design.engine import network_conflicts
from task_flow.incremental_resources import PrefixResourceState
from tests.test_capacity_execution import fixture_scene, message_chain
from task_flow.joint_network import optimize
from design.search import branch_and_bound
from design.engine import SearchLimitError
from itertools import product


def varied_capacity_inputs(size):
    """New labels, policy versions, cooldowns, stocks and resource scales."""
    from tests.test_capacity_execution import configure
    from task_flow.capacity_execution import validate_policy, reference_attachment
    rng = random.Random(30700+size)
    codes = {}; artifacts = []; owners = []
    for i in range(size):
        uid = f'partner-{size}-{i}'; owners.append(uid)
        for role in ('R','D','A','C'):
            alias = uid+'-'+role; codes[alias] = role
            artifacts.append(dict(id=alias,role='coordination',attributes={'physical_id':uid},
                capacity=3,consumable=bool(i%2),inventory=2,cooldown_s=0))
    scene = configure(dict(artifacts=artifacts,policies={}),codes)
    cooldowns = {uid:rng.choice([0,100,200]) for uid in owners}
    by_id = {a['id']:a for a in artifacts}
    for a in artifacts: a['cooldown_s'] = cooldowns[a['attributes']['physical_id']]/1000
    model = scene['policies']['multi_role_capacity']
    by_resource = {r['resource_id']:r for r in model['resources']}
    for r in model['resources']:
        r['limit'] = rng.choice([1,2,3,'2.5'])
        r['policy_version'] = f'varied-v{size}'
    for rule in model['rules']: rule['cooldown_ms'] = cooldowns[by_resource[rule['resource_id']]['uid']]
    validate_policy(scene)
    scene['resource_groups'] = [dict(id=f'group-{size}',capacity=rng.randrange(1,5),
        artifacts=[a['id'] for a in rng.sample(artifacts,min(len(artifacts),size+1))])]
    scene['policies'].update(network_search_method='branch_and_bound',max_network_combinations=100000,
        max_network_search_nodes=100000,article_table10=False)
    groups = []
    for t in range(1+size%5):
        options = []
        for j in range(1+size%3):
            sender = rng.choice(owners)+'-'+rng.choice(['R','D'])
            receiver = rng.choice(owners)+'-'+rng.choice(['D','A'])
            via = [rng.choice(owners)+'-C'] if rng.randrange(2) else []
            start = rng.randrange(5)*250; end = start+rng.choice([0,250,1000])
            c = message_chain(scene,f'mission-{size}-{t}',sender,receiver,via,start/1000,end/1000)
            relay_owners = {by_id[a]['attributes']['physical_id'] for a in via}
            for item in c['plan']['resource_usage']:
                a = by_id[item['artifact']];uid = a['attributes']['physical_id']
                item['end_s'] = (end+cooldowns[uid])/1000
                item['inventory'] = int(a['consumable'] and uid in relay_owners)
            c.update(id=f'option-{size}-{t}-{j}',score=rng.choice([.2,.6,.6000000000000001,1.]),
                start_s=start/1000,end_s=end/1000)
            assert c['execution']['capacity_ledger']==reference_attachment(c['task'],[],c['execution'],scene)
            options.append(c)
        groups.append(options)
    if len(groups)>1:
        scene['dependencies']=[dict(before=groups[0][0]['task'],after=groups[1][0]['task'],gap_s=.1)]
    return scene,groups


class PrefixStateTests(unittest.TestCase):
    def test_has_conflicts_matches_full_conflict_result(self):
        scene, chains = self.fixture()
        state = PrefixResourceState(scene)
        for chain in chains:
            mark = state.checkpoint(); state.push(chain)
            self.assertEqual(state.has_conflicts(), bool(state.conflicts()))
            state.rollback(mark)
        state.close()

    def test_first_conflict_is_a_valid_diagnostic(self):
        scene, chains = self.fixture()
        state = PrefixResourceState(scene)
        mark = state.checkpoint(); state.push(chains[0]); state.push(chains[1])
        first = state.first_conflict()
        self.assertIsNotNone(first)
        self.assertIn('code', first)
        state.rollback(mark); state.close()
    def fixture(self):
        scene = fixture_scene()
        scene['resource_groups'] = [dict(id='shared-aliases', capacity=1, artifacts=['R17', 'C17'])]
        chains = [message_chain(scene, 'renamed-alpha', 'R17', 'D17', [], 0, 1),
                  message_chain(scene, 'renamed-beta', 'D26', 'A173', ['C17'], .5, 1.5),
                  message_chain(scene, 'renamed-gamma', 'D17', 'A199', [], 1, 2)]
        return scene, chains

    def assert_prefix(self, state, prefix, scene):
        self.assertEqual(state.depth, len(prefix))
        self.assertEqual(state.conflicts(), network_conflicts(prefix, scene))

    def test_nested_marks_are_lifo_unique_and_owned(self):
        s, chains = self.fixture(); state = PrefixResourceState(s); other = PrefixResourceState(s)
        a = state.checkpoint(); state.push(chains[0]); b = state.checkpoint(); state.push(chains[1])
        for bad in (a, other.checkpoint(), object()):
            with self.assertRaises(ValueError): state.rollback(bad)
            self.assert_prefix(state, chains[:2], s)
        state.rollback(b); self.assert_prefix(state, chains[:1], s)
        with self.assertRaises(ValueError): state.rollback(b)
        state.rollback(a); self.assert_prefix(state, [], s)
        new = state.checkpoint()
        with self.assertRaises(ValueError): state.rollback(a)
        state.rollback(new); self.assertEqual(state.mark_depth, 0)
        state.close(); state.close(); other.close()
        for operation in (state.checkpoint, lambda: state.push(chains[0]), state.conflicts, lambda: state.rollback(new)):
            with self.assertRaises(ValueError): operation()

    def test_normal_conflict_keeps_state_then_rollback_restores_caches(self):
        s, chains = self.fixture(); state = PrefixResourceState(s)
        root = state.checkpoint(); state.push(chains[0]); self.assert_prefix(state, chains[:1], s)
        mark = state.checkpoint(); state.push(chains[1]); self.assertTrue(state.conflicts())
        result = state.conflicts(); result.clear(); self.assertTrue(state.conflicts())
        self.assert_prefix(state, chains[:2], s)
        nested = state.checkpoint(); state.push(chains[2]); self.assert_prefix(state, chains, s)
        state.rollback(nested); self.assert_prefix(state, chains[:2], s)
        state.rollback(mark); self.assert_prefix(state, chains[:1], s)
        state.rollback(root); self.assert_prefix(state, [], s)
        d = state.diagnostics()
        self.assertEqual(d['new_legacy_events'], d['undone_legacy_events'])
        self.assertEqual(d['new_multi_events'], d['undone_multi_events'])
        self.assertEqual(d['scope_updates'], d['undone_scope_updates'])

    def test_invalid_candidate_push_is_atomic_and_does_not_consume_mark(self):
        s, chains = self.fixture(); state = PrefixResourceState(s)
        a = state.checkpoint(); state.push(chains[0]); self.assert_prefix(state, chains[:1], s)
        b = state.checkpoint()
        for mutation in ('scope', 'missing', 'resource', 'amount', 'artifact'):
            c = deepcopy(chains[1])
            if mutation == 'scope': c = deepcopy(chains[0])
            if mutation == 'missing': del c['execution']['capacity_ledger']
            if mutation == 'resource': c['execution']['capacity_ledger']['resources'][0]['resource_id'] = 'unknown'
            if mutation == 'amount': c['execution']['capacity_ledger']['resources'][0]['segments'][0]['amount'] = 'NaN'
            if mutation == 'artifact': c['plan']['resource_usage'][0]['artifact'] = 'unknown'
            with self.assertRaises((ValueError, KeyError)) as original: network_conflicts(chains[:1]+[c], s)
            with self.assertRaises(type(original.exception)) as incremental: state.push(c)
            self.assertEqual(str(original.exception), str(incremental.exception))
            self.assert_prefix(state, chains[:1], s)
            self.assertEqual(state.mark_depth, 2)
        state.push(chains[1]); self.assert_prefix(state, chains[:2], s)
        state.rollback(b); state.rollback(a)

    def test_owned_scene_and_candidate_events_do_not_leak(self):
        s, chains = self.fixture(); fixed = deepcopy(s); state = PrefixResourceState(s)
        root = state.checkpoint(); saved = deepcopy(chains[0]); state.push(chains[0])
        for artifact in s['artifacts']:
            if artifact['attributes']['physical_id'] == '17': artifact['capacity'] = 0
        s['policies']['multi_role_capacity']['resources'][0]['limit'] = '0'
        chains[0]['plan']['resource_usage'].clear()
        chains[0]['execution']['capacity_ledger']['resources'].clear()
        self.assert_prefix(state, [saved], fixed)
        state.rollback(root)
        other = PrefixResourceState(s)
        b = other.checkpoint(); other.push(saved); self.assert_prefix(other, [saved], s); other.rollback(b)

    def test_scope_without_events_and_inventory_without_capacity_change(self):
        s, chains = self.fixture()
        for artifact in s['artifacts']: artifact.update(consumable=True, inventory=1)
        state = PrefixResourceState(s); prefix = []; marks = []
        for i in range(3):
            c = deepcopy(chains[0]); c['task'] = f'job-{i}'
            c['execution']['capacity_ledger']['works'] = [{'scope_id': f'scope-{i}'}]
            c['execution']['capacity_ledger']['resources'] = []
            for usage in c['plan']['resource_usage']: usage.update(capacity=0, inventory=1)
            marks.append(state.checkpoint()); state.push(c); prefix.append(c); self.assert_prefix(state, prefix, s)
        self.assertTrue(any(c['code'] == 'PHYSICAL_INVENTORY' for c in state.conflicts()))
        while marks: state.rollback(marks.pop()); prefix.pop(); self.assert_prefix(state, prefix, s)

    def test_numeric_context_change_blocks_use_but_allows_cleanup(self):
        s, chains = self.fixture(); state = PrefixResourceState(s)
        mark = state.checkpoint(); state.push(chains[0])
        with localcontext() as context:
            context.prec = getcontext().prec + 10
            with self.assertRaisesRegex(ValueError, 'numeric context changed'): state.conflicts()
            with self.assertRaisesRegex(ValueError, 'numeric context changed'): state.push(chains[1])
            state.rollback(mark)
        self.assert_prefix(state, [], s)

    def test_stateless_checkers_are_not_called_or_shared(self):
        s, chains = self.fixture(); expected = network_conflicts(chains, s); state = PrefixResourceState(s)
        with (patch('task_flow.capacity_execution.conflicts', side_effect=AssertionError('shared reference')),
              patch('design.engine.network_conflicts', side_effect=AssertionError('shared reference'))):
            root = state.checkpoint()
            for c in chains: state.push(c)
            self.assertEqual(state.conflicts(), expected)
            state.rollback(root)

    def test_random_backtracking_legacy_float_inventory_groups_and_dependencies(self):
        rng = random.Random(12804)
        for trial in range(12):
            scene = dict(artifacts=[dict(id=str(i), capacity=2, consumable=True, inventory=2,
                cooldown_s=.2, attributes={'physical_id': str(i//2)}) for i in range(6)],
                resource_groups=[dict(id='g', capacity=3, artifacts=['0', '2', '4'])],
                dependencies=[dict(before='t0', after='t1', gap_s=.1)],
                policies={'physical_resource_mode': 'shared_equipment_v1'})
            pool = []
            for i in range(20):
                start = rng.choice([0., .1, 1.]); end = start+rng.choice([0., .2, 1.])
                alias = str(rng.randrange(6))
                c = dict(task=f't{i}', start_s=start, end_s=end, artifacts={'role': alias})
                if i % 2:
                    c['plan'] = dict(resource_usage=[dict(artifact=alias, start_s=start, end_s=end,
                        capacity=rng.choice([.1, .2, 1.]), inventory=rng.choice([0, 1]))])
                pool.append(c)
            state = PrefixResourceState(scene); prefix = []; marks = []
            for _ in range(90):
                if marks and (len(marks) > 6 or rng.random() < .45):
                    state.rollback(marks.pop()); prefix.pop()
                else:
                    c = rng.choice(pool); marks.append(state.checkpoint()); state.push(c); prefix.append(c)
                self.assert_prefix(state, prefix, scene)
            while marks: state.rollback(marks.pop()); prefix.pop(); self.assert_prefix(state, prefix, scene)

    def test_high_precision_and_touching_multi_events(self):
        s, chains = self.fixture()
        for precision in (6, 28, 70):
            with localcontext() as context:
                context.prec = precision
                state = PrefixResourceState(s); marks = []; prefix = []
                for i, amount in enumerate(['1E-80', '1.000000000000000000001', '1E+50', '0']):
                    c = deepcopy(chains[0]); c['task'] = str(i)
                    c['execution']['capacity_ledger']['works'] = [{'scope_id': str(i)}]
                    for row in c['execution']['capacity_ledger']['resources']:
                        row['segments'] = [dict(start_ms=i*1000, end_ms=(i+1)*1000, amount=amount)]
                    marks.append(state.checkpoint()); state.push(c); prefix.append(c); self.assert_prefix(state, prefix, s)
                while marks: state.rollback(marks.pop()); prefix.pop(); self.assert_prefix(state, prefix, s)

    def test_failed_conflict_scan_does_not_publish_partial_cache(self):
        s, chains = self.fixture()
        bad = chains[0]['execution']['capacity_ledger']['resources'][0]['resource_id']
        for r in s['policies']['multi_role_capacity']['resources']:
            if r['resource_id'] == bad: r['limit'] = 'NaN'
        state = PrefixResourceState(s); mark = state.checkpoint(); state.push(chains[0])
        with self.assertRaises(ValueError): state.conflicts()
        state.rollback(mark)
        self.assert_prefix(state, [], s)

    def test_exception_after_push_writes_restores_data_cache_and_metrics(self):
        scene, chains = self.fixture(); state = PrefixResourceState(scene)
        root = state.checkpoint(); state.push(chains[0]); self.assert_prefix(state,chains[:1],scene)
        trial = state.checkpoint(); before = state.diagnostics()
        with patch.object(state,'_observe',side_effect=OSError('diagnostic fault')):
            with self.assertRaisesRegex(OSError,'diagnostic fault'): state.push(chains[1])
        after = state.diagnostics()
        for key in ('new_legacy_events','new_multi_events','pushes','scope_updates','distributions'):
            self.assertEqual(before[key],after[key])
        self.assertGreater(after['failed_push_undone_events'],0)
        self.assert_prefix(state,chains[:1],scene)
        state.push(chains[1]); self.assert_prefix(state,chains[:2],scene)
        state.rollback(trial); state.rollback(root)

    def test_invalid_model_is_not_disabled_and_close_still_invalidates_on_sink_error(self):
        scene, chains = self.fixture(); scene['policies']['multi_role_capacity'] = None
        with self.assertRaises(TypeError): PrefixResourceState(scene)
        scene, chains = self.fixture()
        class BadSink(dict):
            def update(self,*args,**kwargs): raise OSError('sink failed')
        state = PrefixResourceState(scene,diagnostics=BadSink()); mark = state.checkpoint()
        with self.assertRaisesRegex(OSError,'sink failed'): state.close()
        with self.assertRaisesRegex(ValueError,'closed'): state.rollback(mark)
        state.close()

    def test_varied_multi_capacity_models_and_rollback_trajectories(self):
        rng = random.Random(5901)
        for size in (1,2,3,4,7,11):
            scene, groups = varied_capacity_inputs(size)
            state = PrefixResourceState(scene); marks = []; prefix = []
            for _ in range(100):
                if marks and (len(prefix)==len(groups) or rng.random()<.45):
                    state.rollback(marks.pop());prefix.pop()
                else:
                    c = rng.choice(groups[len(prefix)])
                    marks.append(state.checkpoint());state.push(c);prefix.append(c)
                self.assert_prefix(state,prefix,scene)
            while marks:state.rollback(marks.pop());prefix.pop();self.assert_prefix(state,prefix,scene)
            self.assertEqual(state.mark_depth,0)
            state.close()


class SearchStateTests(unittest.TestCase):
    def generic(self, count=3):
        scene = dict(artifacts=[dict(id='a',capacity=100,consumable=False,inventory=0,cooldown_s=0)],
            policies=dict(max_network_search_nodes=1000))
        groups = [[dict(id=f'c{t}-{i}',task=f'job-{t}',score=1-i*.1,start_s=0,end_s=1,
            artifacts={'any':'a'}) for i in range(2)] for t in range(count)]
        return scene, groups

    def test_joint_modes_preserve_all_search_evidence_and_unknown_semantics(self):
        from tests.test_joint_network import inputs
        rng = random.Random(876)
        for i in range(35):
            scene, groups, mapping = inputs()
            scene['policies']['max_network_search_nodes'] = rng.choice([1, 5, 19, 100000])
            scene['policies']['table10_score_bound'] = bool(i % 2)
            for group in groups:
                for c in group: c['score'] = rng.choice([.2,.2,.6000000000000001,1.])
            if i % 3 == 0:
                for a in scene['artifacts']: a['attributes'].pop('max_tracks',None)
            expected = optimize(groups,scene,mapping)
            diagnostics = {}
            actual = optimize(groups,scene,mapping,resource_check='incremental_v1',resource_diagnostics=diagnostics)
            self.assertEqual(actual,expected)
            self.assertEqual(diagnostics['final_depth'],0)
            self.assertEqual(diagnostics['final_mark_depth'],0)
            self.assertEqual(diagnostics['new_legacy_events'],diagnostics['undone_legacy_events'])

    def test_disabled_path_never_creates_state_and_exhaustive_reports_fallback(self):
        from tests.test_joint_network import inputs
        s,g,m = inputs()
        with patch('task_flow.incremental_resources.PrefixResourceState',side_effect=AssertionError('disabled')):
            optimize(g,s,m)
            s['policies']['network_search_method'] = 'exhaustive'
            d = {}; expected = optimize(g,s,m)
            self.assertEqual(optimize(g,s,m,resource_check='incremental_v1',resource_diagnostics=d),expected)
            self.assertEqual(d['mode'],'stateless')
            self.assertEqual(d['reason'],'exhaustive_search')
        with self.assertRaises(ValueError): optimize(g,s,m,resource_check='unknown')
        self.assertIsNone(optimize([[]],s,m,resource_check='incremental_v1')[0])

    def test_all_failure_exits_unwind_before_close(self):
        for fault in ('none','budget','strict_budget','callback','query','push','numeric_context'):
            with self.subTest(fault=fault), localcontext():
                scene, groups = self.generic()
                if 'budget' in fault: scene['policies']['max_network_search_nodes'] = 1
                if fault == 'push': groups[1][0]['artifacts']['any'] = 'unknown'
                instances = []
                closed = []
                class Observed(PrefixResourceState):
                    queries = 0
                    def conflicts(self):
                        self.queries += 1
                        if fault == 'query' and self.queries == 2: raise ValueError('query fault')
                        return super().conflicts()
                    def close(self):
                        closed.append((self.depth,self.mark_depth))
                        super().close()
                def factory(doc):
                    value = Observed(doc); instances.append(value); return value
                def article(prefix,doc):
                    if fault == 'callback' and len(prefix) == 2: raise ValueError('callback fault')
                    if fault == 'numeric_context': getcontext().prec += 1
                    return dict(status='pass')
                operation = lambda: branch_and_bound(groups,scene,network_conflicts,
                    allow_incomplete=fault!='strict_budget',conflict_state_factory=factory,
                    cooperation_check=article if fault in ('callback','numeric_context') else None)
                if fault in ('strict_budget','callback','query','push','numeric_context'):
                    with self.assertRaises((ValueError,KeyError,SearchLimitError)): operation()
                else: operation()
                self.assertEqual(closed,[(0,0)])
                d = instances[0].diagnostics()
                self.assertEqual(d['new_legacy_events'],d['undone_legacy_events'])
                self.assertEqual(d['final_depth'],0)

    def test_generic_custom_checker_and_iterative_deep_search_are_preserved(self):
        scene, groups = self.generic()
        self.assertEqual(branch_and_bound(groups,scene,lambda p,d:[])[0][2],1.)
        # No recursion in state cleanup, even beyond the Python call-stack limit.
        scene = dict(artifacts=[],policies=dict(max_network_search_nodes=2000))
        groups = [[dict(id=str(i),task=str(i),score=1,plan={'resource_usage':[]})] for i in range(1050)]
        diagnostics = {}
        factory = lambda doc: PrefixResourceState(doc,diagnostics=diagnostics)
        self.assertEqual(branch_and_bound(groups,scene,network_conflicts,conflict_state_factory=factory)[0][2],1.)
        self.assertEqual(diagnostics['max_depth'],1050)
        self.assertEqual(diagnostics['final_depth'],0)

    def test_controller_option_binding_and_validation(self):
        from tests.test_formation_pre_run import config,stages
        from workflow_tools.run_formation_analysis import configuration_binding,preflight
        before = config(); after = deepcopy(before); after['joint_resource_check'] = 'incremental_v1'
        changed = {s for s in stages() if configuration_binding(before,s)!=configuration_binding(after,s)}
        self.assertEqual(changed,{'input_preflight','joint_network'})
        before['joint_resource_check'] = 'stateless'
        self.assertEqual(configuration_binding(before,'joint_network'),
            configuration_binding(config(),'joint_network'))
        for invalid in ('forward_check',None,True):
            bad = config(); bad['joint_resource_check'] = invalid
            with self.assertRaisesRegex(ValueError,'resource checker'): preflight(bad)

    def test_benchmark_outputs_bind_inputs_and_refuse_overwrite(self):
        from workflow_tools.benchmark_joint_resources import main
        scene, groups = self.generic(2)
        scene['policies'].update(network_search_method='branch_and_bound',max_network_combinations=1000)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root/'scene.json';source.write_text(json.dumps(scene))
            args = ['--scene',str(source),'--nodes','50','--communication-model','directed']
            for i, group in enumerate(groups):
                p = root/f'pool-{i}.json';p.write_text(json.dumps(group));args += ['--pool',str(p)]
            results = []
            for mode in ('stateless','incremental_v1'):
                target = root/(mode+'.json')
                main(args+['--resource-check',mode,'--output',str(target)])
                results.append(json.loads(target.read_text()))
                with self.assertRaisesRegex(ValueError,'must be new'):main(args+['--output',str(target)])
            self.assertEqual(results[0]['projection_sha256'],results[1]['projection_sha256'])
            self.assertEqual(results[0]['input_hashes'],results[1]['input_hashes'])
            self.assertGreater(results[1]['peak_memory']['bytes'],0)

    def test_varied_multi_capacity_search_matches_exhaustive(self):
        for size in (1,2,3,4,7,11):
            scene,groups = varied_capacity_inputs(size);mapping = dict(communication_model='directed')
            expected = None
            for chosen in product(*groups):
                if network_conflicts(chosen,scene):continue
                key = (-sum(c['score'] for c in chosen)/len(groups),tuple(c['id'] for c in chosen))
                if expected is None or key<expected:expected=key
            original = optimize(groups,scene,mapping)
            result = optimize(groups,scene,mapping,resource_check='incremental_v1')
            self.assertEqual(original[0],result[0])
            self.assertEqual(original[1]['nodes'],result[1]['nodes'])
            self.assertEqual(original[1]['feasible'],result[1]['feasible'])
            self.assertEqual(original[1]['optimality'],result[1]['optimality'])
            self.assertEqual(None if result[0] is None else result[0][0],expected)
            for budget in (1,3,10):
                scene['policies']['max_network_search_nodes']=budget
                left=optimize(groups,scene,mapping)
                right=optimize(groups,scene,mapping,resource_check='incremental_v1')
                self.assertEqual(left[0],right[0])
                self.assertEqual(left[1]['nodes'],right[1]['nodes'])


if __name__ == '__main__': unittest.main()
