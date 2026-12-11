"""Export a pending review or evaluate one explicitly reviewed recovery plan.

Run from repository root with python -m workflow_tools.evaluate_recovered_plan.
Existing files are never overwritten.
"""
import argparse
import json
from pathlib import Path

from fdna.recovered_plan_fdna import run


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recovery',required=True,type=Path)
    parser.add_argument('--review',type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--scenario',default='reviewed-recovery-context-v1')
    args=parser.parse_args()
    recovery=json.loads(args.recovery.read_text(encoding='utf-8-sig'))
    review=json.loads(args.review.read_text(encoding='utf-8-sig')) if args.review else None
    result=run(recovery,review,scenario=args.scenario)
    args.output.mkdir(parents=True,exist_ok=True)
    exports={'recovery_fdna_report.json':result,'review.json':result['review']}
    if any((args.output/name).exists() for name in exports):
        parser.error('Output files already exist; use a new directory.')
    for name,value in exports.items():
        with (args.output/name).open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps({'status':result['status'],'weighted_effectiveness':result['weighted_effectiveness'],
                      'pending_count':len(result['pending']),'output':str(args.output)},ensure_ascii=False))


if __name__=='__main__':main()
