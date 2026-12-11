"""Review gates and independent equation checks; fixture uses task contexts."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from fdna.model import ModelError
from fdna.recovered_plan_fdna import draft, run, verify


def ledger():
    nodes=[];edges=[];targets={}
    for task in ('T1','T2','T3'):
        for i in range(3):
            n=f'{task}_{i}'
            nodes.append(dict(id=n,task=task,stage_index=i,member=n,role=('insight','coordination','manifestation')[i],
                              physical_id='shared' if i==1 else n,capability='cap'+str(i),
                              capability_identity='shared-cap' if i==1 else n,root=task!='T1' or i==0))
            if task=='T1' and i:edges.append(dict(feeder=f'{task}_{i-1}',receiver=n))
        targets[task]=n
    return dict(nodes=nodes,edges=edges,targets=targets,ledger_sha256='a'*64,recovery_sha256='b'*64,scenario='synthetic')


def approved(l):
    review=draft(l)
    for row in [review['decision'],review['metric'],*review['nodes'],*review['roots'],*review['edges']]:
        row.update(status='approved_assumption',basis='Synthetic test only',source_refs=['test:explicit-assumption'])
    review['metric']['definition']='Synthetic operability, not a success probability'
    for row in review['roots']:row['value']=[30,58,74.8][int(row['node'][-1])]
    for row in review['edges']:row.update(alpha=.7,beta=75)
    for row in review['targets']:row['weight']=1/3
    review['aggregation'].update(basis='Synthetic equal weights',source_refs=['test:weights'])
    return review


class RecoveredFDNATest(unittest.TestCase):
    def setUp(self):
        self.l=ledger()
        self.mock=patch('fdna.recovered_plan_fdna.context',return_value=self.l)
        self.mock.start();self.addCleanup(self.mock.stop)

    def test_pending_does_not_publish_scores(self):
        r=run({})
        self.assertEqual(r['status'],'blocked_pending_review')
        self.assertIsNone(r['weighted_effectiveness']);self.assertIsNone(r['evaluation'])

    def test_equations_and_shared_capability_contexts(self):
        r=run({},approved(self.l),scenario='synthetic')
        self.assertAlmostEqual(r['weighted_effectiveness'],.7176666666666667)
        values={n['id']:n['value'] for n in r['evaluation']['nodes']}
        self.assertEqual(values['T1_1'],51)
        self.assertEqual(values['T2_1'],58)
        self.assertEqual(r['independent_verification']['status'],'passed')
        self.assertEqual(verify({},r)['status'],'passed')

    def test_missing_fields_block_or_reject(self):
        for section,field in [('roots','value'),('edges','alpha'),('targets','weight')]:
            with self.subTest(section=section):
                review=approved(self.l);review[section][0][field]=None
                self.assertEqual(run({},review)['status'],'blocked_pending_review')
        for mutation in ('stale','duplicate','nan','range','unknown','malformed','weights'):
            with self.subTest(mutation=mutation):
                review=approved(self.l)
                if mutation=='stale':review['ledger_sha256']='stale'
                if mutation=='duplicate':review['nodes'].append(deepcopy(review['nodes'][0]))
                if mutation=='nan':review['roots'][0]['value']=float('nan')
                if mutation=='range':review['edges'][0]['alpha']=1.1
                if mutation=='unknown':review['nodes'][0]['extra']='x'
                if mutation=='malformed':review['metric']=[]
                if mutation=='weights':review['targets'][0]['weight']=.5
                with self.assertRaises(ModelError):run({},review)

    def test_zero_edge_all_retained_case(self):
        self.l['edges']=[]
        for n in self.l['nodes']:n['root']=True
        self.assertAlmostEqual(run({},approved(self.l))['weighted_effectiveness'],.748)

    def test_result_tampering(self):
        r=run({},approved(self.l));r['weighted_effectiveness']=1
        with self.assertRaises(ModelError):verify({},r)


if __name__=='__main__':unittest.main()
