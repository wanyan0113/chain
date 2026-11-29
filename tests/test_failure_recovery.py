"""Synthetic recovery tests; no real case, reasoner or device execution."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from task_flow.contracts import ContractError
from task_flow.failure_recovery import run_failure_recovery
from task_flow.failure_recovery_verify import verify_failure_recovery
from task_flow.joint_identity import sha
from task_flow.team_optimization import main
import tests.test_primary_standby as fixture


def policy(**changes):
    value = dict(format_version='failure-recovery-policy-1.0', pending_assignment_policy='failed_only',
        in_progress_policy='retain_healthy_restart_failed', charge_policy='full_cost_on_start',
        task_priority='dependency_then_task_id', switch_time_s=.2,
        switch_cost=dict(value=.5, unit='credit/use'), max_variants_per_task=1000,
        max_networks=10000, max_schedule_checks=100000, top_k=5, source_refs=['synthetic-policy'],
        weights=dict(time=.1, accuracy=.8, cost=.1))
    value.update(changes)
    return value


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.guard = patch('task_flow.team_optimization_verify.verify_team_optimization', return_value=fixture.CHECK)
        self.guard.start()
        self.addCleanup(self.guard.stop)
        self.source, self.names = fixture.primary_source()
        self.normal = fixture.optimize(self.source)

    def event(self, keys=('y',), time=2.2):
        return dict(format_version='failure-event-1.0', event_id='synthetic-outage',
            kind='resource_unavailable', observed_at_s=time,
            failed_artifacts=[self.names[k] for k in keys], source_refs=['synthetic-observation'])

    def run_checked(self, event=None, config=None):
        report = run_failure_recovery(self.normal, event or self.event(), config or policy())
        check = verify_failure_recovery(report)
        self.assertEqual(check['status'], 'passed', check)
        return report

    def test_shared_best_backup_waits_and_preserves_healthy_work(self):
        before = deepcopy(self.normal)
        report = self.run_checked()
        self.assertEqual(report['status'], 'recovery_selected')
        tasks = report['ranked_plans'][0]['network']['tasks']
        a, b = tasks['factory-task1'], tasks['factory-task2']
        self.assertEqual(a['stages'][-1]['member'], self.names['x'])
        self.assertGreaterEqual(a['stages'][-1]['start_ms'], 3000)
        self.assertTrue(b['stages'][-1]['retained'])
        self.assertTrue(any(x['aborted'] for x in a['history']))
        self.assertEqual(a['incurred_cost'], 3)
        self.assertEqual(a['metrics']['cost'], 4.5)
        self.assertEqual(self.normal, before)

    def test_unused_failure_and_completed_network_unchanged(self):
        for event in (self.event(('v',)), self.event(('y',), time=4)):
            self.assertEqual(self.run_checked(event)['status'], 'unaffected')

    def test_no_remaining_candidates(self):
        report = self.run_checked(self.event(('x', 'y', 'v', 'w', 'z')))
        self.assertEqual(report['status'], 'no_recovery_in_declared_candidate_set')

    def test_deadline_and_budget(self):
        report = self.run_checked(config=policy(deadlines_s={'factory-task1':2.3}))
        self.assertEqual(report['status'], 'no_recovery_in_declared_candidate_set')
        report = self.run_checked(config=policy(max_networks=1))
        self.assertEqual(report['optimality'], 'not_proven')

    def test_reoptimize_pending_and_two_backgrounds(self):
        for prefix in ('factory-', 'observatory-'):
            source, names = fixture.primary_source(prefix)
            normal = fixture.optimize(source)
            event = self.event()
            event['failed_artifacts'] = [names['y']]
            report = run_failure_recovery(normal, event, policy(pending_assignment_policy='reoptimize_pending'))
            self.assertEqual(verify_failure_recovery(report)['status'], 'passed')

    def test_invalid_input_and_tampering(self):
        with self.assertRaises(ContractError):
            run_failure_recovery(self.normal, self.event(), policy(switch_cost=dict(value=1,unit='wrong')))
        report = self.run_checked()
        report['ranked_plans'][0]['score'] = -1
        report['result_hash'] = sha({k:v for k,v in report.items() if k!='result_hash'})
        self.assertEqual(verify_failure_recovery(report)['status'], 'failed')

    def test_original_cli_recovery_branch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, value in [('normal',self.normal), ('event',self.event()), ('policy',policy())]:
                (root/(name+'.json')).write_text(json.dumps(value), encoding='utf-8')
            self.assertEqual(main(['--normal-report',str(root/'normal.json'), '--failure-event',str(root/'event.json'),
                '--recovery-policy',str(root/'policy.json'), '--output-dir',str(root/'out')]),0)
            self.assertTrue((root/'out'/'failure_recovery.json').exists())

    def test_physical_alias_expansion(self):
        for a in self.source['input_snapshot']['scene']['artifacts']:
            if a['id'] in (self.names['y'], self.names['v']):
                a['attributes']['physical_id'] = 'shared-device'
        self.normal = fixture.optimize(self.source)
        report = self.run_checked()
        self.assertIn(self.names['v'], report['expanded_failed_artifacts'])

    def test_fixed_schedule_rejected_and_schedule_budget_honest(self):
        source, _ = fixture.primary_source(fixed=True)
        with self.assertRaises(ContractError):
            run_failure_recovery(fixture.optimize(source), self.event(), policy())
        report = self.run_checked(config=policy(max_schedule_checks=1))
        self.assertEqual(report['optimality'], 'not_proven')

    def test_live_relay_failure_reroutes(self):
        source, names = fixture.primary_source(route_variants=True)
        for row in source['input_snapshot']['config']['execution']['member_metrics']:
            if row['artifact'] == names['v']:
                row['accuracy'] = 1
        self.normal = fixture.optimize(source, weights=dict(time=0, accuracy=1, cost=0))
        event = self.event(time=2.05)
        # Only the chosen route is failed; the other route remains available.
        chosen = next(source['candidates'][c] for c in self.normal['selected_candidate_ids']
                      if source['candidates'][c]['task']=='factory-task1')
        relay = next(m['route']['via'][0] for m in chosen['execution']['messages'] if m['route']['via'])
        event['failed_artifacts'] = [relay]
        report = self.run_checked(event)
        self.assertEqual(report['status'], 'recovery_selected')
        switches = report['simulation_state']['switch_log']
        self.assertTrue(any(s['reason']=='relay_reroute' for s in switches))


if __name__ == '__main__':
    unittest.main()
