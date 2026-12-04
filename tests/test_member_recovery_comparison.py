"""Reuse the original recovery engine; no hand-made replacement ranking."""
from copy import deepcopy
from io import BytesIO
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from task_flow.member_network import compile_selected_network
from task_flow.member_criticality import analyze
from task_flow.criticality_recovery import compare_recovery
from task_flow.failure_recovery_verify import verify_failure_recovery
from task_flow.contracts import ContractError
from tests.test_failure_recovery import policy
from tests.test_member_criticality import config
import tests.test_primary_standby as fixture


class MemberRecoveryComparisonTests(unittest.TestCase):
    def setUp(self):
        self.guard=patch('task_flow.team_optimization_verify.verify_team_optimization',return_value=fixture.CHECK)
        self.guard.start();self.addCleanup(self.guard.stop)
        self.source,self.names=fixture.primary_source()
        self.normal=fixture.optimize(self.source)
        self.graph=compile_selected_network(self.normal,interaction_scope='role_pair')
        cfg=config(self.graph);cfg['sampling'].update(method='monte_carlo',samples=10)
        self.analysis=analyze(self.graph,cfg)

    def test_recovery_uses_same_event_and_keeps_complete_verified_reports(self):
        before=deepcopy(self.normal)
        member=next(m['id'] for m in self.graph['members'] if self.names['y'] in m['role_ids'])
        scenario=dict(format_version='member-recovery-comparison-1.0',observed_at_s=2.2,
                      members=[member],policy=policy())
        result,archives=compare_recovery(self.normal,self.graph,self.analysis,scenario)
        row=result['rows'][0];self.assertTrue(row['fixed_at_same_event']['unable_to_complete_tasks'])
        self.assertTrue(row['full_network_recovered']);self.assertEqual(row['verification']['status'],'passed')
        with ZipFile(BytesIO(archives[member])) as archive:report=json.loads(archive.read('failure_recovery.json'))
        self.assertEqual(verify_failure_recovery(report)['status'],'passed')
        self.assertEqual(report['input_snapshot']['event']['observed_at_s'],2.2)
        self.assertEqual(before,self.normal)

    def test_late_failure_retains_completed_tasks(self):
        member=next(m['id'] for m in self.graph['members'] if self.names['y'] in m['role_ids'])
        result,_=compare_recovery(self.normal,self.graph,self.analysis,
            dict(format_version='member-recovery-comparison-1.0',observed_at_s=4,members=[member],policy=policy()))
        self.assertEqual(result['rows'][0]['fixed_at_same_event']['unable_to_complete_tasks'],[])
        self.assertEqual(result['rows'][0]['recovery_status'],'unaffected')

    def test_whole_member_aliases_and_budget_not_called_infeasible(self):
        for a in self.source['input_snapshot']['scene']['artifacts']:
            if a['id'] in (self.names['y'],self.names['v']):a['attributes']['physical_id']='one-device'
        normal=fixture.optimize(self.source);graph=compile_selected_network(normal,interaction_scope='role_pair')
        cfg=config(graph);cfg['sampling'].update(method='monte_carlo',samples=5);analysis=analyze(graph,cfg)
        result,_=compare_recovery(normal,graph,analysis,
            dict(format_version='member-recovery-comparison-1.0',observed_at_s=2.2,members=['one-device'],policy=policy(max_networks=1)))
        row=result['rows'][0]
        self.assertEqual(set(row['expanded_failed_roles']),{self.names['y'],self.names['v']})
        self.assertEqual(row['recovery_optimality'],'not_proven')
        with self.assertRaises(ContractError):compare_recovery(normal,graph,analysis,
            dict(format_version='member-recovery-comparison-1.0',observed_at_s=2.2,members=['not-a-member'],policy=policy()))


if __name__=='__main__':unittest.main()
