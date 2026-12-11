"""Pack or independently replay a portable recovery FDNA snapshot."""
import argparse
from pathlib import Path

from design.knowledge import read_knowledge_json
from fdna.recovery_bundle import pack,verify,encode


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='operation',required=True)
    build=sub.add_parser('pack');build.add_argument('--source-gzip',required=True,type=Path);build.add_argument('--report',required=True,type=Path)
    check=sub.add_parser('verify');check.add_argument('--bundle',required=True,type=Path)
    for item in (build,check):item.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    if args.output.exists():parser.error('Output already exists; choose a new file')
    if args.operation=='pack':
        content=pack(args.source_gzip.read_bytes(),read_knowledge_json(args.report.read_text(encoding='utf-8-sig')))
    else:content=encode(verify(args.bundle.read_bytes()))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('xb') as stream:stream.write(content)
    print(str(args.output))


if __name__=='__main__':main()
