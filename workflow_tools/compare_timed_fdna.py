"""Export a pending or reviewed same-event output-quality comparison."""
import argparse
import json
from pathlib import Path

from design.knowledge import read_knowledge_json
from fdna.timed_fdna_comparison import run


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recovery',required=True,type=Path)
    parser.add_argument('--recovered-review',required=True,type=Path)
    parser.add_argument('--comparison-review',type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--scenario',default='reviewed-recovery-context-v1')
    args=parser.parse_args()
    files=[args.output/'report.json',args.output/'comparison_review.json']
    if any(p.exists() for p in files):parser.error('Output already exists; use a new directory')
    def load(p):return read_knowledge_json(p.read_text(encoding='utf-8-sig'))
    result=run(load(args.recovery),load(args.recovered_review),load(args.comparison_review) if args.comparison_review else None,scenario=args.scenario)
    args.output.mkdir(parents=True,exist_ok=True)
    for p,value in zip(files,[result,result['review']]):
        with p.open('x',encoding='utf8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(dict(status=result['status'],fixed_weighted_output=result['fixed_weighted_output'],
                         recovered_weighted_output=result['recovered_weighted_output'],recovery_gain=result['recovery_gain']),ensure_ascii=False))


if __name__=='__main__':main()
