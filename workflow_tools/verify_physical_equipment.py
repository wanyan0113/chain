"""Frozen fifteen-case migration and recovery evidence in a NEW output directory.

Does not rerun/change upstream candidate generation, scoring or normal selection.
All new approvals here are explicit synthetic experiment assumptions.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from fdna.team_selected_bridge import selected_team_report
from fdna.capability_state_bridge import draft
from fdna.physical_migration import migrate
from fdna.edge_analysis import analyze
from fdna.edge_analysis_io import direct_jobs,outputs,source_provenance
from fdna.edge_analysis_verify import verify
from fdna.equipment_recovery import recover
from fdna.structure import digest
from fdna.workflow_common import dumps,write_bundle

ROOT=Path(__file__).resolve().parents[1]


def run(out, *, recovery=True):
    out=Path(out)
    if out.exists():raise ValueError('choose a new output directory; existing cases/reports are preserved')
    def read(path):return json.loads(path.read_text(encoding='utf8'))
    base=ROOT/'data/fdna/fifteen_capability_states'
    normal=read(ROOT/'formation_generator/selected_small_case/runs/declared-work-optimization-v1/team_optimization.json')
    # Real independent upstream verifier, no synthetic mocks in this evidence run.
    report=selected_team_report(normal,capability_evidence=True,physical_identity=True)
    mapping=draft(report,'fifteen-declared-work-scenario',physical_identity=True)
    write_bundle(out/'draft',{'source_report.json':dumps(report),'mapping_draft.json':dumps(mapping)})
    mapping=deepcopy(mapping)
    mapping['review_gate'].update(status='approved_assumption',reviewed_by='repository synthetic physical-identity experiment',
        note='Explicit re-review: physical ID + canonical capability, same selected stages, synthetic support equations; no empirical claim.')
    for state in mapping['states']:
        state.update(review_status='approved_assumption',review_note='Simulated realization of a distinct equipment capability, with physical aliases reviewed.',
            metric=dict(definition='simulated capability realization in this scenario',raw_range=[0,1],direction='higher_is_better',normalization='100*x'))
    for edge in mapping['reviews']:edge.update(status='approved_assumption',rationale='Explicit simulation: same reviewed adjacent capability support; equipment identity does not add/remove dependencies.')
    bundle,config,comparison=migrate(read(base/'input.json'),read(base/'config.json'),report,mapping)
    result=analyze(direct_jobs(bundle),config,source_provenance());audit=verify(result)
    old=analyze(direct_jobs(read(base/'input.json')),read(base/'config.json'));verify(old)
    new_rows={(r['id'],r['fraction']):r for r in result['jobs'][0]['nodes_analysis']['rankings']}
    errors=[abs(r['mean_loss']-new_rows[comparison['old_to_new'][r['id']],r['fraction']]['mean_loss']) for r in old['jobs'][0]['nodes_analysis']['rankings']]
    comparison.update(single_capability_max_loss_difference=max(errors),normal_selection=normal['selected_candidate_ids'],
        physical_equipment_count=len(report['physical_identity']['equipment']),role_count=len(report['physical_identity']['role_to_physical']),
        selected_equipment_count=len(result['jobs'][0]['equipment_analysis']['equipment']))
    if max(errors)>config['tolerance']:raise ValueError('migration changed original single-capability losses')
    files={'source_report.json':dumps(report),'mapping.json':dumps(mapping),'input.json':dumps(bundle),'config.json':dumps(config),
        'migration_comparison.json':dumps(comparison),'web_request.json':dumps(dict(mode='edge_analysis',source_kind='direct',input=bundle,config=config))}
    write_bundle(out/'inputs',files);write_bundle(out/'analysis',outputs(result,audit))
    summary=dict(status='passed',migration=comparison,verification=audit,equipment_201=next(r for r in result['jobs'][0]['equipment_analysis']['rankings'] if r['id']=='physical-201' and r['fraction']==0))
    if recovery:
        tasks={t['id'] for t in normal['search_scene']['tasks']}
        request=dict(physical_id='physical-201',observed_at_s=17.,source_refs=['explicit simulated physical outage at 17s'],task_weights={t:1/len(tasks) for t in sorted(tasks)})
        policy=dict(format_version='failure-recovery-policy-1.0',pending_assignment_policy='failed_only',
            in_progress_policy='retain_healthy_restart_failed',charge_policy='full_cost_on_start',task_priority='dependency_then_task_id',
            switch_time_s=.2,switch_cost=dict(value=.5,unit=normal['search_scene']['policies']['cost_unit']),
            max_variants_per_task=1000,max_networks=10000,max_schedule_checks=100000,top_k=5,
            weights=normal['weights'],source_refs=['explicit simulated recovery experiment; unchanged existing recovery engine'])
        link,full=recover(normal,bundle['mapping'],request,policy)
        write_bundle(out/'recovery',{'request.json':dumps(request),'policy.json':dumps(policy),'link.json':dumps(link),
            'recovery_report.json':dumps(full),'capability_proposal.json':dumps(link['recovered_capabilities'])})
        summary['recovery']=dict(status=link['recovery_status'],verification=link['verification'],fixed_at_same_event=link['fixed_at_same_event'],
            recovered_fdna_status=link['recovered_capabilities']['fdna_status'])
    write_bundle(out/'summary',{'summary.json':dumps(summary)})
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output-dir',type=Path,required=True);p.add_argument('--skip-recovery',action='store_true')
    a=p.parse_args();print(dumps(run(a.output_dir,recovery=not a.skip_recovery)))
