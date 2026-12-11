import unittest
from copy import deepcopy
from unittest.mock import patch

from fdna.model import ModelError
from fdna.timed_fdna_comparison import run


def fixture():
    nodes=[dict(id=t,task=t,stage_index=2,member=t,physical_id=t,role='manifestation',root=True,capability='end') for t in ['T2','T3']]
    ledger=dict(nodes=nodes,edges=[],targets={'T2':'T2','T3':'T3'},ledger_sha256='a'*64)
    baseline=dict(tasks={t:{'original_candidate_id':t} for t in ['T1','T2','T3']},unable_to_complete_tasks=['T1'],recovery_sha256='b'*64)
    metric=dict(status='approved_assumption',definition='Synthetic output quality',normalization='explicit_0_100',basis='Test only',source_refs=['test:metric'])
    restored=dict(status='complete',review=dict(metric=metric,roots=[dict(node=t,value=74.8) for t in ['T2','T3']],edges=[]),
                  ledger=dict(nodes=nodes+[dict(id='T1',capability='end')],targets={t:t for t in ['T1','T2','T3']}),
                  targets=[dict(task=t,weight=1/3,state=65.7 if t=='T1' else 74.8) for t in ['T1','T2','T3']])
    source=dict(effective_policy={},input_snapshot=dict(normal_report=dict(source_report=dict(candidates={t:dict(plan=dict(steps=[dict(required_capabilities=['end'])])) for t in ['T1','T2','T3']}))))
    return source,baseline,ledger,restored


def approve(review):
    r=deepcopy(review)
    for row in [r['decision'],r['time_basis'],r['absent_output'],*r['nodes'],*r['roots'],*r['edges']]:
        row.update(status='approved_assumption',basis='Explicit synthetic test',source_refs=['test:assumption'])
    return r


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        self.source,self.baseline,self.ledger,self.restored=fixture()
        for name,value in [('recovered.run',self.restored),('fixed.build',self.baseline),('fixed_context',self.ledger)]:
            p=patch('fdna.timed_fdna_comparison.'+name,return_value=value);p.start();self.addCleanup(p.stop)

    def review(self):return approve(run(self.source)['review'])

    def test_pending_never_scores(self):
        r=run(self.source)
        self.assertEqual(r['status'],'blocked_pending_review');self.assertIsNone(r['recovery_gain'])

    def test_absence_is_not_zero_fdna(self):
        r=run(self.source,review=self.review())
        self.assertAlmostEqual(r['fixed_weighted_output'],.49866666666666665)
        self.assertAlmostEqual(r['recovered_weighted_output'],.7176666666666667)
        self.assertAlmostEqual(r['recovery_gain'],.219)
        self.assertIsNone(r['rows'][0]['fixed_fdna_state'])
        self.assertEqual(r['rows'][0]['fixed_contribution'],0)
        self.assertEqual(r['independent_verification']['status'],'passed')

    def test_shared_root_and_binding_cannot_drift(self):
        for kind in ['root','binding','duplicate','metric_binding']:
            r=self.review()
            if kind=='root':r['roots'][0]['value']=20
            if kind=='binding':r['ledger_sha256']='wrong'
            if kind=='duplicate':r['roots'].append(deepcopy(r['roots'][0]))
            if kind=='metric_binding':r['recovered_review_sha256']='wrong'
            with self.subTest(kind=kind),self.assertRaises(ModelError):run(self.source,review=r)

    def test_deadline_and_missing_recovered_review_block(self):
        review=self.review();self.source['effective_policy']['deadlines_s']={'T1':25}
        self.assertIsNone(run(self.source,review=review)['recovery_gain'])
        self.source['effective_policy']={};self.restored['status']='blocked_pending_review'
        self.assertIsNone(run(self.source,review=self.review())['recovery_gain'])

    def test_unsupported_rule_and_malformed_inputs_rejected(self):
        for kind in ['time','mode','nan','unknown']:
            r=self.review()
            if kind=='time':r['time_basis']['mode']='same_deadline'
            if kind=='mode':r['absent_output']['mode']='zero_capability'
            if kind=='nan':r['roots'][0]['value']=float('nan')
            if kind=='unknown':r['weights']={'T1':1}
            with self.subTest(kind=kind),self.assertRaises(ModelError):run(self.source,review=r)

    def test_changed_target_capability_rejected(self):
        self.restored['ledger']['nodes'][-1]['capability']='different'
        with self.assertRaises(ModelError):run(self.source)

    def test_no_fixed_outputs_has_no_fabricated_model(self):
        self.ledger['nodes']=[];self.ledger['targets']={}
        self.baseline['unable_to_complete_tasks']=['T1','T2','T3']
        r=run(self.source,review=self.review())
        self.assertEqual(r['fixed_weighted_output'],0)
        self.assertIsNone(r['model'])
        self.assertTrue(all(row['fixed_fdna_state'] is None for row in r['rows']))

    def test_unchanged_dependency_parameters_are_locked(self):
        n=dict(id='R2',task='T2',stage_index=0,member='R2',physical_id='R2',role='insight',root=True,capability='start')
        self.ledger['nodes'].append(n);self.ledger['nodes'][0]['root']=False
        self.ledger['edges']=[dict(feeder='R2',receiver='T2')]
        self.restored['review']['roots']=[dict(node='R2',value=30),dict(node='T3',value=74.8)]
        self.restored['review']['edges']=[dict(feeder='R2',receiver='T2',alpha=.6,beta=80)]
        r=self.review();r['edges'][0].update(alpha=.9,beta=80)
        with self.assertRaises(ModelError):run(self.source,review=r)
        r['edges'][0]['alpha']=.6
        result=run(self.source,review=r)
        self.assertEqual(result['independent_verification']['scalar_maximum_error'],0)


if __name__=='__main__':unittest.main()
