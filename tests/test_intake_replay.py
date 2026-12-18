"""Call-local evidence ownership and invalidation probes."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from task_flow.contracts import ContractError
from task_flow.intake_replay import _CapabilityReplay, _hash


class ReplayTests(unittest.TestCase):
    def test_local_binding_expiry_mutation_and_independent_calls(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);knowledge=root/'facts.ttl';knowledge.write_text('original')
            evidence={'knowledge':{'files':[{'path':'facts.ttl','sha256':_hash(knowledge)}]}}
            with patch('task_flow.intake_replay.ROOT',root), patch('task_flow.physical_candidates.verify',return_value={'status':'passed','rows':[1]}) as verify:
                first=_CapabilityReplay()
                with first:
                    audit=first.check(evidence);audit['rows'].append(2)
                    self.assertEqual(first.check(evidence)['rows'],[1])
                    with _CapabilityReplay() as second:second.check(evidence)
                    self.assertEqual(verify.call_count,2)
                    changed=deepcopy(evidence);changed['extra']='tampered'
                    with self.assertRaisesRegex(ContractError,'evidence changed'):first.check(changed)
                    knowledge.write_text('changed at same path')
                    with self.assertRaisesRegex(ContractError,'evidence changed'):first.check(evidence)
                with self.assertRaisesRegex(ContractError,'outside'):first.check(evidence)
                self.assertIsNone(first._audit)

    def test_compilation_is_checked_before_binding_and_changes_rejected(self):
        with patch('task_flow.physical_candidates.verify',return_value={'status':'passed'}), patch('task_flow.task_scoped_input._verify_compilation',return_value={'status':'passed','items':[1]}) as verify:
            with _CapabilityReplay() as replay, patch.object(replay,'check') as capability:
                args=({'input':1},{'proof':2},[{'compiled':3}])
                audit=replay.compilation(*args);audit['items'].append(2)
                self.assertEqual(replay.compilation(*args)['items'],[1])
                self.assertEqual(verify.call_count,1);capability.assert_called_once_with(args[1])
                changed=deepcopy(args);changed[2][0]['compiled']=4
                with self.assertRaisesRegex(ContractError,'compilation changed'):replay.compilation(*changed)
                self.assertEqual(verify.call_count,2)

    def test_failed_initial_verification_does_not_cache_success(self):
        with patch('task_flow.physical_candidates.verify',side_effect=[ContractError('original failure'),{'status':'passed'}]) as verify:
            with _CapabilityReplay() as replay:
                with self.assertRaisesRegex(ContractError,'original failure'):replay.check({})
                self.assertIsNone(replay._signature)
                with self.assertRaises(KeyError):replay.check({})
                self.assertEqual(verify.call_count,2)

    def test_compilation_failure_keeps_original_error_and_retry_is_fresh(self):
        with patch('task_flow.physical_candidates.verify'), patch('task_flow.task_scoped_input._verify_compilation',side_effect=[ContractError('first historical error'),{'status':'passed'}]) as verify:
            with _CapabilityReplay() as replay:
                with self.assertRaisesRegex(ContractError,'first historical error'):replay.compilation({}, {}, [])
                self.assertIsNone(replay._compiled_signature)
                self.assertEqual(replay.compilation({}, {}, [])['status'],'passed')
                self.assertEqual(verify.call_count,2)

    def test_changed_verifier_source_cannot_inherit_audit(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);knowledge=root/'facts.ttl';knowledge.write_text('original')
            code=root/'verifier.py';code.write_text('version one')
            evidence={'knowledge':{'files':[{'path':'facts.ttl','sha256':_hash(knowledge)}]}}
            with patch('task_flow.intake_replay.ROOT',root),patch('task_flow.physical_candidates.verify',return_value={'status':'passed'}) as verify:
                with _CapabilityReplay() as replay:
                    replay._code=((code,_hash(code)),)
                    replay.check(evidence);code.write_text('version two')
                    with self.assertRaisesRegex(ContractError,'evidence changed'):replay.check(evidence)
                    self.assertEqual(verify.call_count,2)


if __name__=='__main__':unittest.main()
