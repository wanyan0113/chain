"""Synthetic comparison check on the real fifteen-case recovery report.

The reviewed assumptions are an explicit test, not empirical approvals.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from design.knowledge import read_knowledge_json
from fdna.structure import digest
from fdna.timed_fdna_comparison import run,verify


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recovery',required=True,type=Path)
    parser.add_argument('--recovered-review',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    names=['pending.json','synthetic_comparison_review.json','synthetic_result.json','verification.json']
    if any((args.output/n).exists() for n in names):parser.error('Use a new output directory')
    recovery=read_knowledge_json(args.recovery.read_text(encoding='utf-8-sig'))
    restored_review=read_knowledge_json(args.recovered_review.read_text(encoding='utf-8-sig'))
    before=digest(recovery)
    pending=run(recovery,restored_review)
    assert pending['status']=='blocked_pending_review' and pending['recovery_gain'] is None
    review=deepcopy(pending['review'])
    assert not review['edges'] and len(review['roots'])==7
    for row in [review['decision'],review['time_basis'],review['absent_output'],*review['nodes'],*review['roots']]:
        row.update(status='approved_assumption',basis='Synthetic integration check, not empirical approval',source_refs=['synthetic-comparison:explicit-output-rule'])
    result=run(recovery,restored_review,review)
    assert result['status']=='complete'
    assert abs(result['fixed_weighted_output']-.49866666666666665)<1e-12
    assert abs(result['recovered_weighted_output']-.7176666666666667)<1e-12
    assert abs(result['recovery_gain']-.219)<1e-12
    row=next(r for r in result['rows'] if r['task']=='job-T14')
    assert row['fixed_fdna_state'] is None and row['fixed_contribution']==0
    audit=verify(recovery,result)
    assert digest(recovery)==before
    args.output.mkdir(parents=True,exist_ok=True)
    for name,value in zip(names,[pending,review,result,audit]):
        with (args.output/name).open('x',encoding='utf8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(dict(status='passed',scope='synthetic_review_on_real_recovery',gain=result['recovery_gain'],
                         verification=result['independent_verification']),ensure_ascii=False))


if __name__=='__main__':main()
