import json
import unittest
import tempfile
from unittest.mock import patch
from excel_entry import member_analysis_lab as web


class MemberAnalysisWebTests(unittest.TestCase):
    def request(self):
        config=json.loads((web.ROOT/'data/member_analysis/small_case_simulated_probabilities.json').read_text(encoding='utf8'))
        return dict(mode='member_analysis',normal_source_hash='a'*64,
                    interaction_scope='role_pair',config=config)

    def test_limits_and_source_identifiers(self):
        self.assertEqual(web.validate_request(self.request())['normal_job'],'baseline')
        for change in ({'normal_job':'../report'}, {'normal_source_hash':'x'},
                       {'include_recovery':1}):
            value=self.request();value.update(change)
            with self.assertRaises(ValueError):web.validate_request(value)
        value=self.request();value['config']['sampling']['samples']=10001
        with self.assertRaises(ValueError):web.validate_request(value)

    def test_recovery_nan_rejected(self):
        value=self.request();value.update(include_recovery=True,recovery_event=dict(
            observed_at_s=float('nan'),switch_time_s=.2,switch_cost=.5,pending_policy='failed_only'))
        with self.assertRaises(ValueError):web.validate_request(value)

    def test_changed_source_rejected_before_analysis(self):
        with patch.object(web,'load_source',return_value=({'changed':True},'primary')):
            with self.assertRaisesRegex(ValueError,'来源已变化'):
                web.run_job(web.validate_request(self.request()),None,lambda _:None)

    def test_actual_analysis_run(self):
        source=web.source_view()
        request=web.validate_request(self.request())
        request['normal_source_hash']=source['normal_source_hash']
        request['config']['sampling']['samples']=10
        with tempfile.TemporaryDirectory() as folder:
            result=web.run_job(request,web.ROOT.__class__(folder),lambda _:None)
            self.assertEqual(result['analysis']['independent_verification']['status'],'passed')
            self.assertIsNone(result['recovery_comparison'])

    def test_static_routes_and_traversal(self):
        for suffix in ('','/app.js','/style.css'):
            status,body,_=web.get('/experiment-lab/member-analysis'+suffix)
            self.assertEqual(status,200);self.assertTrue(body)
        self.assertEqual(web.get('/experiment-lab/member-analysis/../../file')[0],404)
        with self.assertRaises(ValueError):web.get('/experiment-lab/member-analysis/source/../file')

    def test_archived_source_binding_and_identity(self):
        value=web.source_view()
        self.assertEqual(value['normal_source_hash'],value['graph']['source_report_sha256'])
        self.assertIsNotNone(value['archived'])
        self.assertTrue(value['recovery_supported'])
        self.assertEqual(value['archived']['analysis']['removals']['physical-201']['all_role_ids'],['A68','D101'])
        self.assertIn('structural_comparison',value['archived']['analysis'])
        self.assertTrue(value['archived']['analysis']['structural_comparison']['cycle_search']['complete'])
        self.assertEqual(value['archived']['analysis']['structural_comparison']['activity_loop']['source']['reference'],'11')


if __name__=='__main__':unittest.main()
