"""Explicit synthetic integration check on a real fifteen-case recovery report.

Does not approve real data and does not compare recovery gains.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from fdna.recovered_plan_fdna import run, verify
from fdna.structure import digest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recovery',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    recovery=json.loads(args.recovery.read_text(encoding='utf-8-sig'))
    original=digest(recovery)
    pending=run(recovery)
    assert pending['status']=='blocked_pending_review' and pending['weighted_effectiveness'] is None
    ledger=pending['ledger'];review=deepcopy(pending['review'])
    # This checker intentionally supports only the documented reference case.
    assert len(ledger['nodes'])==9 and len(ledger['edges'])==2 and len(review['roots'])==7
    for row in [review['decision'],review['metric'],*review['nodes'],*review['roots'],*review['edges']]:
        row.update(status='approved_assumption',basis='Explicit synthetic integration test; not empirical approval',
                   source_refs=['synthetic-check:declared-values-v1'])
    review['metric']['definition']='Synthetic task output operability, 0..100; not task success probability'
    nodes={n['id']:n for n in ledger['nodes']}
    for row in review['roots']:row['value']=[30,58,74.8][nodes[row['node']]['stage_index']]
    for row in review['edges']:row.update(alpha=.7,beta=75)
    for row in review['targets']:row['weight']=1/3
    review['aggregation'].update(basis='Synthetic equal task weights',source_refs=['synthetic-check:equal-weights'])
    result=run(recovery,review)
    assert abs(result['weighted_effectiveness']-.7176666666666667)<1e-12
    values={n['id']:n['value'] for n in result['evaluation']['nodes']}
    shared=[n for n in ledger['nodes'] if n['member']=='D33']
    assert len(shared)==2 and len({n['capability_identity'] for n in shared})==1
    assert {values[n['id']] for n in shared}=={51,58}
    assert not any(n['member']=='D101' for n in ledger['nodes'])
    assert sum(n['kind']=='retained_in_progress_forecast' for n in ledger['nodes'])==2
    audit=verify(recovery,result)
    assert digest(recovery)==original
    args.output.mkdir(parents=True,exist_ok=True)
    exports={'pending.json':pending,'synthetic_review.json':review,'synthetic_result.json':result,'verification.json':audit}
    if any((args.output/name).exists() for name in exports):parser.error('Use a new output directory')
    for name,value in exports.items():
        with (args.output/name).open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(dict(status='passed',scope='synthetic_review_on_real_recovery',
                         score=result['weighted_effectiveness'],independent=result['independent_verification'],
                         comparison_with_fixed_assignment='not_run'),ensure_ascii=False))


if __name__=='__main__':main()
