"""Production may reuse structure only within one score/audit pair."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from task_flow import team_evaluation as metrics
from task_flow.contracts import ContractError
from workflow_tools.run_formation_analysis import effective_stage_config


class PairedChecksTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'arbitrary.json'
        self.path.write_text(json.dumps({'type':'object', 'required':['value'],
            'properties':{'value':{'type':'integer'}}}), encoding='utf8')
        self.row = {'value':1}
        validator = metrics.Draft202012Validator
        self.calls = self.enterContext(patch.object(metrics, 'Draft202012Validator', wraps=validator))

    def check(self):
        metrics._check_structure(self.path, self.row)

    def test_default_and_standalone_always_validate(self):
        self.check()
        self.check()
        self.assertEqual(self.calls.call_count, 2)

    def test_one_use_only(self):
        with metrics.paired_registry_checks() as phase:
            with phase('generation'):
                self.check()
            with phase('verification'):
                self.check()
                self.assertEqual(self.calls.call_count, 1)
                self.check()
        self.check()
        self.assertEqual(self.calls.call_count, 3)

    def test_mutation_is_rechecked_even_when_true_equals_one(self):
        with metrics.paired_registry_checks() as phase:
            with phase('generation'):
                self.check()
            self.row['value'] = True
            with phase('verification'), self.assertRaises(ContractError):
                self.check()
        self.assertEqual(self.calls.call_count, 2)

    def test_changed_rule_blocks(self):
        with metrics.paired_registry_checks() as phase:
            with phase('generation'):
                self.check()
            self.path.write_text('{"required":["other"]}', encoding='utf8')
            with phase('verification'), self.assertRaises(ContractError):
                self.check()

    def test_invalid_first_pass_leaves_no_receipt(self):
        self.row.clear()
        with metrics.paired_registry_checks() as phase:
            with phase('generation'), self.assertRaises(ContractError):
                self.check()
            with phase('verification'), self.assertRaises(ContractError):
                self.check()
        self.assertEqual(self.calls.call_count, 2)

    def test_equal_new_object_and_unrelated_session(self):
        with metrics.paired_registry_checks() as phase:
            with phase('generation'):
                self.check()
            self.row = dict(self.row)
            with phase('verification'):
                self.check()
        with metrics.paired_registry_checks() as phase:
            with phase('verification'):
                self.check()
        self.assertEqual(self.calls.call_count, 3)

    def test_other_rules_work(self):
        self.path.write_text('{"properties":{"value":{"multipleOf":1}}}', encoding='utf8')
        with metrics.paired_registry_checks() as phase:
            with phase('generation'):
                self.check()
            with phase('verification'):
                self.check()
        self.assertEqual(self.calls.call_count, 1)

    def test_policy_is_part_of_stage_identity(self):
        stage = 'task/X/score'
        self.assertNotIn('mode', effective_stage_config({}, stage))
        self.assertEqual(effective_stage_config({'mode':'production'}, stage)['mode'], 'production')
