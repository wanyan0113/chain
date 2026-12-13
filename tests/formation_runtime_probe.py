"""Benign subprocess fixture for lock/failure/crash tests, never formation work."""
import argparse
import os
from pathlib import Path
import sys

from workflow_tools.formation_runtime import Runtime,run_lock


def action(path):
    (path/'value.json').write_text('{"synthetic_runtime_fixture":true}',encoding='utf-8')
    return ['value.json'],[]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--mode',choices=['fail','crash','hold','resume'],required=True)
    args=parser.parse_args()
    runtime=Runtime(args.root,'subprocess-fixture',resume=args.mode=='resume')
    try:
        with run_lock(runtime.root):
            if args.mode=='hold':
                def hold(path):
                    result=action(path);print('READY',flush=True);sys.stdin.readline();return result
                runtime.stage('up',[],lambda:1,hold)
            else:
                runtime.stage('prefix',[],lambda:1,action)
                def later(path):
                    result=action(path)
                    if args.mode=='crash':os._exit(17)
                    if args.mode=='fail':raise RuntimeError('synthetic normal failure')
                    return result
                runtime.stage('later',['prefix'],lambda:1,later)
    except Exception as exc:
        print(type(exc).__name__+': '+str(exc),flush=True)
        return 3
    return 0


if __name__=='__main__':raise SystemExit(main())
