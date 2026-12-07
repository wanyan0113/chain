"""Team shape adapter must preserve capability identity and selection proof."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from fdna.team_selected_bridge import selected_team_report
from fdna.capability_state_bridge import draft

ROOT=Path(__file__).resolve().parents[1]


class TeamCapabilityEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=json.loads((ROOT/'formation_generator/selected_small_case/runs/declared-work-optimization-v1/team_optimization.json').read_text(encoding='utf8'))

    def adapt(self,source,**kwargs):
        # Isolate evidence projection; the fresh integration independently runs
        # the real upstream verifier (including the exhaustive optimizer check).
        with patch('task_flow.team_optimization_verify.verify_team_optimization',return_value={'status':'passed'}):
            return selected_team_report(source,**kwargs)

    def test_selected_canonical_capabilities_project_to_nine_states(self):
        report=self.adapt(self.source,capability_evidence=True)
        m=draft(report,'test-scene')
        self.assertEqual((len(m['states']),len(m['reviews'])),(9,6))
        self.assertEqual({n['subject'] for n in m['states']},{'R95','D101','A68','R33','D33','A112','R87','D132','A134'})
        self.assertTrue(all(n['capability'].startswith('urn:declared-work:') for n in m['states']))
        self.assertTrue(all(len(n['task_references'])==1 for n in m['states']))

    def test_missing_ontology_capability_is_rejected(self):
        report=deepcopy(self.source);cid=report['selected_candidate_ids'][0]
        a=next(a for a in report['source_report']['analyses'] if cid in a['candidate_ids'])
        member=report['source_report']['candidates'][cid]['plan']['steps'][0]['members'][0]
        a['ontology_inference']['relations']['capabilities'][member]=[]
        with self.assertRaisesRegex(ValueError,'本体能力证据'):self.adapt(report,capability_evidence=True)

    def test_failed_contribution_is_not_accepted(self):
        report=deepcopy(self.source);cid=report['selected_candidate_ids'][0]
        chain=report['source_report']['candidates'][cid];step=chain['plan']['steps'][0]
        a=next(a for a in report['source_report']['analyses'] if cid in a['candidate_ids'])
        stage=next(s for s in a['stages'] if s['step']['id']==step['step_instance_id'])
        row=next(r for r in stage['contributions'] if r['artifact']==step['members'][0])
        row['capabilities'][step['required_capabilities'][0]]='fail'
        with self.assertRaisesRegex(ValueError,'本体能力证据'):self.adapt(report,capability_evidence=True)

    def test_legacy_shape_stays_explicitly_opt_in(self):
        report=self.adapt(self.source)
        self.assertTrue(all('required_capabilities' not in s for t in report['tasks'] for c in t['chains'] for s in c['plan']['steps']))


if __name__=='__main__':unittest.main()
