"""Export same-event fixed-assignment availability without inventing FDNA scores."""
import argparse
import json
from pathlib import Path

from design.knowledge import read_knowledge_json
from fdna.timed_fixed_baseline import build


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recovery',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():parser.error('Output already exists; choose a new file')
    result=build(read_knowledge_json(args.recovery.read_text(encoding='utf-8-sig')))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf8') as stream:
        json.dump(result,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(dict(status=result['status'],unable_to_complete_tasks=result['unable_to_complete_tasks'],
                         completable_tasks=result['completable_tasks'],recovery_gain=None),ensure_ascii=False))


if __name__=='__main__':main()
