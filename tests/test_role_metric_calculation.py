import unittest
from task_flow.contracts import ContractError

from task_flow.equipment_activity_metrics import prepare
from task_flow.equipment_activity_metrics_verify import verify_projection


class RoleMetricCalculationTests(unittest.TestCase):
    def setUp(self):
        self.document = {
            'format_version': 'equipment-activity-metrics-1.0',
            'source_refs': ['test-role-metric'],
            'member_metrics': [{
                'artifact': 'u-1', 'activity': 'observe',
                'duration_s': 2.0, 'accuracy': 0.9,
                'cost': {'value': 4.0, 'unit': 'CNY'},
                'source_refs': ['test-role-metric'],
                'distance_model': {
                    'distance_unit': 'sim-distance',
                    'time_per_distance_s': 0.1,
                    'accuracy_loss_per_distance': 0.01,
                    'cost_per_distance': 0.5,
                },
            }],
        }
        self.members = {'role-candidate-u-1-insight': {'physical_id': 'u-1', 'role': 'insight'}}
        self.contexts = {('T1', 'u-1'): {
            'task': 'T1', 'artifact': 'u-1',
            'attributes': {'target_distance': {'value': 3, 'unit': 'sim-distance'}},
            'source_refs': ['test-role-metric'], 'blocking_issue_ids': [],
        }}

    def test_role_metric_is_calculated_after_role_binding(self):
        result = prepare(self.document, equipment_ids=['u-1'], members=self.members,
                         task_ids=['T1'], cost_unit='CNY', task_contexts=self.contexts)
        row = result['tasks'][0]['member_metrics'][0]
        self.assertEqual(row['artifact'], 'role-candidate-u-1-insight')
        self.assertAlmostEqual(row['duration_s'], 2.3)
        self.assertAlmostEqual(row['accuracy'], 0.87)
        self.assertAlmostEqual(row['cost']['value'], 5.5)
        self.assertEqual(result['derivation'], 'declared_distance_model_v1')

        audit = verify_projection(result, self.document, equipment_ids=['u-1'], members=self.members,
                                  task_ids=['T1'], cost_unit='CNY', task_contexts=self.contexts)
        self.assertEqual(audit['status'], 'passed')

    def test_nested_base_and_scoped_context(self):
        row = self.document['member_metrics'][0]
        row['distance_model']['base'] = {
            field: row.pop(field) for field in ('duration_s', 'accuracy', 'cost')
        }
        context = self.contexts[('T1', 'u-1')]
        context['artifact'] = {'physical_id': 'u-1', 'scope': 'insight'}
        args = dict(equipment_ids=['u-1'], members=self.members,
                    task_ids=['T1'], cost_unit='CNY', task_contexts=[context])
        result = prepare(self.document, **args)
        self.assertEqual(result['tasks'][0]['member_metrics'][0]['duration_s'], 2.3)
        verify_projection(result, self.document, **args)
        context['attributes']['target_distance']['value'] = 4
        with self.assertRaises(ContractError):
            verify_projection(result, self.document, **args)
        row['duration_s'] = 9
        with self.assertRaises(ContractError):
            prepare(self.document, **args)

    def test_missing_distance_context_is_blocked(self):
        with self.assertRaises(ContractError):
            prepare(self.document, equipment_ids=['u-1'], members=self.members,
                    task_ids=['T1'], cost_unit='CNY', task_contexts={})

    def test_direct_metrics_remain_unchanged_without_model(self):
        document = dict(self.document, member_metrics=[{
            k: v for k, v in self.document['member_metrics'][0].items()
            if k != 'distance_model'
        }])
        result = prepare(document, equipment_ids=['u-1'], members=self.members,
                         task_ids=['T1'], cost_unit='CNY', task_contexts={})
        row = result['tasks'][0]['member_metrics'][0]
        self.assertEqual(row['duration_s'], 2.0)
        self.assertEqual(row['accuracy'], 0.9)
        self.assertEqual(row['cost']['value'], 4.0)


if __name__ == '__main__':
    unittest.main()

