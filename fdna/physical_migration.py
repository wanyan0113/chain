"""Opt-in physical identity migration. Originals are never overwritten.

Drafts reset review status. Compilation requires a newly approved v2 mapping.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from task_flow.physical_identity import registry
from .capability_state_bridge import draft, compile_states, model_template
from .edge_analysis_io import direct_jobs
from .model import ModelError
from .structure import digest
from .workflow_common import dumps, write_bundle


def source_with_identity(report, scene, *, mode='formal'):
    result=deepcopy(report)
    identity=registry(scene,mode=mode)
    if 'physical_identity' in result and result['physical_identity']!=identity:raise ModelError('源报告物理登记与场景冲突')
    result['physical_identity']=identity
    return result


def remap(value, names):
    if isinstance(value,str):return names.get(value,value)
    if isinstance(value,list):return [remap(v,names) for v in value]
    if isinstance(value,dict):
        result={}
        for k,v in value.items():
            key=names.get(k,k);new=remap(v,names)
            if key in result and result[key]!=new:raise ModelError('身份合并后参数或基准冲突，须重新登记：'+key)
            result[key]=new
        return result
    return value


def migrate(bundle, config, report, mapping):
    """Carry numerical settings only after explicit new identity/dependency review."""
    direct_jobs(bundle)  # validate historical sidecar/model before trusting it
    network,side=compile_states(report,mapping)
    old_side=bundle['mapping'];old=old_side['capability_instances'];names=side['legacy_node_mapping']
    if set(old)!=set(names):raise ModelError('新旧能力范围不一致，不能自动搬运参数')
    for n,s in old.items():
        new=side['capability_instances'][names[n]]
        if s['capability']!=new['capability'] or not set(map(digest,s['task_references']))<=set(map(digest,new['task_references'])):raise ModelError('迁移任务来源变化，须重新准备数值输入')
    target=model_template(network,side);old_model=bundle['model']
    edges={}
    for e in old_model['edges']:
        entry=remap(e,names);pair=entry['feeder'],entry['receiver']
        if pair[0]==pair[1]:raise ModelError('身份合并产生自环')
        if pair in edges and edges[pair]!=entry:raise ModelError('重复能力供给参数冲突，不能自动平均')
        edges[pair]=entry
    if set(edges)!={(e['feeder'],e['receiver']) for e in network['edges']}:raise ModelError('依赖审查范围变化，旧参数不可自动沿用')
    target['edges']=[edges[k] for k in sorted(edges)]
    for key in ('case_extension','reported_fit'):
        target[key]=remap(old_model[key],names)
    # Copy indicator semantics only when all merged aliases agree.
    indicators={}
    for n in old_model['nodes']:
        key=names[n['id']];value=remap(n['indicator'],names)
        if key in indicators and indicators[key]!=value:raise ModelError('合并能力SE指标冲突，须重新登记')
        indicators[key]=value
    for n in target['nodes']:n['indicator']=indicators[n['id']]
    result=deepcopy(bundle);result['id']=bundle['id']+'-physical-v1';result['model']=target;result['mapping']=side
    for key in ('scenarios','training_ranges','extension'):
        if key in result:result[key]=remap(bundle[key],names)
    cfg=remap(config,names)
    if len(set(cfg['path_sources']))!=len(cfg['path_sources']):cfg['path_sources']=sorted(set(cfg['path_sources']))
    # Target alias merging changes target aggregation; don't silently sum/renormalize.
    if len(cfg['targets'])!=len(config['targets']):raise ModelError('评价目标合并，须先重新声明任务目标汇总')
    direct_jobs(result)
    from .edge_analysis import validate_config
    validate_config(cfg,result['model'])
    comparison=dict(format_version='physical-migration-comparison-1.0',original_input_sha256=digest(bundle),
        original_config_sha256=digest(config),source_report_sha256=digest(report),new_input_sha256=digest(result),
        old_node_count=len(old),new_node_count=len(network['nodes']),old_edge_count=len(old_model['edges']),new_edge_count=len(network['edges']),
        old_to_new=names,upstream_selection_changed=False,review_gate=deepcopy(mapping['review_gate']))
    return result,cfg,comparison


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['draft','compile','recover'])
    p.add_argument('--report',type=Path,required=True,help='selected adapter report; for recover, original normal optimization report')
    p.add_argument('--scene',type=Path);p.add_argument('--input',type=Path);p.add_argument('--config',type=Path)
    p.add_argument('--mapping',type=Path);p.add_argument('--request',type=Path);p.add_argument('--policy',type=Path)
    p.add_argument('--scenario');p.add_argument('--identity-mode',choices=['formal','legacy_isolated'],default='formal')
    p.add_argument('--output-dir',type=Path,required=True)
    args=p.parse_args(argv)
    def read(path):
        if path is None:p.error('缺少本命令必填的输入文件')
        return json.loads(path.read_text(encoding='utf8'))
    if args.output_dir.exists():p.error('请使用新的输出目录，不能覆盖原案例或历史结果')
    report=read(args.report)
    if args.command=='recover':
        from .equipment_recovery import recover
        bundle=read(args.input);result,recovery=recover(report,bundle['mapping'],read(args.request),read(args.policy))
        files={'恢复衔接.json':dumps(result),'原引擎恢复报告.json':dumps(recovery),'恢复能力待审.json':dumps(result['recovered_capabilities'])}
    elif args.command=='draft':
        report=source_with_identity(report,read(args.scene),mode=args.identity_mode)
        if not args.scenario:p.error('draft需要--scenario')
        mapping=draft(report,args.scenario,physical_identity=True)
        files={'source_report.json':dumps(report),'mapping_draft.json':dumps(mapping),'physical_identity.json':dumps(report['physical_identity'])}
    else:
        result,cfg,comparison=migrate(read(args.input),read(args.config),report,read(args.mapping))
        files={'input.json':dumps(result),'config.json':dumps(cfg),'迁移对照.json':dumps(comparison),
               'web_request.json':dumps(dict(mode='edge_analysis',source_kind='direct',input=result,config=cfg))}
    write_bundle(args.output_dir,files)
    print(dumps(dict(status='pending_review' if args.command=='draft' else 'complete',output_dir=str(args.output_dir))))
    return 0


if __name__=='__main__':raise SystemExit(main())
