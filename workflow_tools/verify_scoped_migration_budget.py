"""Recompute proof boundaries on an actual verified migrated chain pool."""
import argparse
from pathlib import Path

from design.knowledge import read_knowledge_json
from fdna.structure import digest
from fdna.workflow_common import dumps, write_bundle
from task_flow.contracts import require
from task_flow.team_optimization import run_team_optimization
from task_flow.team_optimization_verify import verify_team_optimization


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args();require(not args.output_dir.exists(),'请使用新输出目录')
    report=read_knowledge_json(args.report.read_text(encoding='utf8'))
    require(report['result_sha256']==digest({k:v for k,v in report.items() if k!='result_sha256'}),'报告摘要错误')
    source=report['new_team'];before=digest(source)
    limited=run_team_optimization(source,max_network_nodes=1)
    check=verify_team_optimization(limited,max_reference_combinations=10)
    require(limited['optimality']=='not_proven' and check['status']=='passed' and
            not check['reference_complete'] and not check['optimality_verified'],'预算耗尽不得升级为最优证明')
    partial=verify_team_optimization(report['new_optimization'],max_reference_combinations=1)
    require(partial['status']=='passed' and not partial['reference_complete'] and
            not partial['optimality_verified'],'独立参考未完成时不得声称已独立核对最优性')
    require(digest(source)==before,'预算检查修改了原链池')
    summary=dict(status='passed',limited_search=dict(optimality=limited['optimality'],verification=check),
                 limited_reference=partial,source_unchanged=True,source_sha256=before)
    write_bundle(args.output_dir,{'verification.json':dumps(summary)})
    print(dumps(summary));return 0


if __name__=='__main__':raise SystemExit(main())
