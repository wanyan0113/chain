"""Task-output semantics and approval gates; synthetic cases, no OWL mock."""
from copy import deepcopy
import unittest

from fdna.formation_source import POLICY
from fdna.formation_source_verify import verify_projection
from fdna.formation_task_outputs import draft, check_review, compile_review
from tests.test_formation_source import fixture, project


def source(shared=False):
    b=fixture(['C3'])
    if shared:
        other=deepcopy(b['chains']['chain-1']);other['task']='task-2'
        b['chains']['chain-2']=other
        e=deepcopy(b['evidence']['chain-1']);e['native']=deepcopy(other)
        b['evidence']['chain-2']=e
    r=project(b)
    r.update(status='candidate_graph_review_pending',relay_policy=deepcopy(POLICY),capacity_binding={'scope':'test-only'})
    r['independent_verification']=verify_projection(b,r)
    return r


def approved_for_test(r):
    """Explicit artificial review decisions, never applied to actual data."""
    review=draft(r)
    for n in review['nodes']:
        n.update(review_status='approved_assumption',review_note='synthetic test identity')
        n['metric'].update(status='approved_assumption',note='synthetic test metric')
    for e in review['edges']:
        e.update(review_status='approved_assumption',review_note='synthetic test product relation')
    review['review_gate']=dict(status='approved_assumption',reviewed_by='unit-test',note='not actual-case approval')
    return review


class TaskOutputTests(unittest.TestCase):
    def test_draft_is_pending(self):
        r=source();review=draft(r)
        self.assertEqual(check_review(r,review)['status'],'graph_review_pending')
        self.assertTrue(all(n['metric']['status']=='pending' for n in review['nodes']))
        with self.assertRaises(ValueError):compile_review(r,review)

    def test_shared_partner_outputs_stay_task_local(self):
        r=source(shared=True);review=draft(r)
        self.assertEqual(len(r['candidate_graph']['nodes']),2)
        self.assertEqual(len(review['nodes']),4)
        self.assertEqual(len(review['edges']),2)
        self.assertEqual(len(review['shared_partners']),2)
        ids={n['id']:n for n in review['nodes']}
        self.assertTrue(all(ids[e['feeder']]['task_id']==ids[e['receiver']]['task_id'] for e in review['edges']))

    def test_compile_reuses_physical_subjects(self):
        r=source(shared=True);network,model,side=compile_review(r,approved_for_test(r))
        self.assertEqual(len(network['nodes']),4)
        self.assertEqual(len(model['subjects']),2)
        self.assertEqual(side['node_semantics'],'task_conditioned_outputs')
        self.assertTrue(all(e['alpha'] is None and e['beta'] is None for e in model['edges']))

    def test_relay_path_retained_without_c_state(self):
        r=source();review=draft(r)
        self.assertEqual(len(review['nodes']),2)
        self.assertEqual(review['edges'][0]['path'],['R1','C3','D2'])
        self.assertEqual(review['edges'][0]['classification'],'relayed')

    def test_same_uid_different_task_capability_outputs(self):
        b=fixture(same_uid=True);r=project(b)
        r.update(status='candidate_graph_review_pending',relay_policy=deepcopy(POLICY),capacity_binding={})
        r['independent_verification']=verify_projection(b,r)
        review=draft(r);_,model,_=compile_review(r,approved_for_test(r))
        self.assertEqual(len(review['nodes']),2)
        self.assertEqual(len(model['subjects']),1)
        self.assertEqual(review['edges'][0]['classification'],'internal_handoff')

    def test_metric_pending_blocks_even_when_gate_approved(self):
        r=source();review=approved_for_test(r);review['nodes'][0]['metric']['status']='pending'
        with self.assertRaises(ValueError):compile_review(r,review)

    def test_edge_pending_blocks_even_when_gate_approved(self):
        r=source();review=approved_for_test(r);review['edges'][0]['review_status']='pending'
        with self.assertRaises(ValueError):compile_review(r,review)

    def test_source_hash_mutation_rejected(self):
        r=source();review=draft(r);review['source_projection_content_sha256']='other'
        with self.assertRaises(ValueError):check_review(r,review)

    def test_path_mutation_rejected(self):
        r=source();review=draft(r);review['edges'][0]['path']=['R1','D2']
        with self.assertRaises(ValueError):check_review(r,review)

    def test_node_identity_mutation_rejected(self):
        r=source();review=draft(r);review['nodes'][0]['physical_id']='new'
        with self.assertRaises(ValueError):check_review(r,review)

    def test_invented_node_or_edge_rejected(self):
        r=source();review=draft(r);extra=deepcopy(review['nodes'][0]);extra['id']='invented'
        review['nodes'].append(extra)
        with self.assertRaises(ValueError):check_review(r,review)

    def test_capacity_policy_mutation_rejected(self):
        r=source();review=draft(r);review['capacity_scope']='new capacity'
        with self.assertRaises(ValueError):check_review(r,review)

    def test_metric_normalization_change_rejected(self):
        r=source();review=approved_for_test(r);review['nodes'][0]['metric']['normalization']='100*x*x'
        with self.assertRaises(ValueError):compile_review(r,review)

    def test_gate_needs_reviewer_and_basis(self):
        r=source();review=approved_for_test(r);review['review_gate']['reviewed_by']=''
        with self.assertRaises(ValueError):check_review(r,review)

    def test_deleted_source_stage_rejected_by_binding(self):
        r=source();review=draft(r);r['facts']['stages'].pop()
        with self.assertRaises(ValueError):check_review(r,review)

    def test_row_order_not_semantic(self):
        r=source();review=approved_for_test(r);review['nodes'].reverse()
        self.assertEqual(check_review(r,review)['status'],'reviewed_structure_ready')


if __name__=='__main__':
    unittest.main()
