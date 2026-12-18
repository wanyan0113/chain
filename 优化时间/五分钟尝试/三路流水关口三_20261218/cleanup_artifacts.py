"""Delete only enumerated pipeline experiment artifacts, preserving sources/summaries."""
from pathlib import Path
from datetime import datetime
import argparse,json,shutil,subprocess

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
GATE2=HERE.parent/'三路流水关口二_20261218'
DROOT=Path('D:/formation-runs').resolve()
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def size(p):return sum(q.stat().st_size for q in p.rglob('*') if q.is_file()) if p.is_dir() else p.stat().st_size
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    assert read(HERE/'status.json')['status']=='completed'
    assert read(HERE/'acceptance-summary.json')['all_three_business_comparisons_passed']
    tracked={ROOT/p for p in subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode('utf-8').split('\0') if p}
    targets=[ROOT/'tmp'/name for name in ('pipeline-gate1-20261218','pipeline-gate2-20261218','pipeline-gate2-v2-20261218')]
    targets += [DROOT/'pipeline-gate2-20261218',DROOT/'pipeline-gate2-v2-20261218']
    for pair in (1,2,3):
        for mode in ('batch','pipeline'):
            stem=f'pipeline-gate2-v2-20261218--gate3-p{pair}-{mode}'
            targets.extend(DROOT/'verified-archives'/(stem+suffix) for suffix in ('.zip','.manifest.json'))
    for folder in (GATE2,HERE):
        for case in folder.iterdir():
            if case.is_dir() and (case/'experiment.json').exists():
                targets.extend(p for p in case.iterdir() if p.is_file() and (p.suffix=='.log' or p.name.endswith('-resources.json') or p.name=='archive.json'))
    probe=HERE.parent/'三路流水关口一_20261218'
    targets += [probe/'tests.log']
    targets=[p.resolve() for p in targets if p.exists()]
    for p in targets:
        assert p.is_relative_to(ROOT/'tmp') or p.is_relative_to(HERE.parent) or p.is_relative_to(DROOT)
        assert p not in (ROOT,ROOT/'tmp',DROOT,DROOT/'verified-archives',HERE.parent)
        assert not p.is_symlink()
        assert not any(t==p or (p.is_dir() and t.is_relative_to(p)) for t in tracked),'tracked source would be removed'
    for root in [p for p in targets if p.is_dir()]:
        for lock in root.rglob('lock_owner.json'):
            assert read(lock).get('state')!='held','held run lock: '+str(lock)
        assert not any(p.is_symlink() for p in root.rglob('*'))
    rows=[dict(path=str(p),bytes=size(p),kind='directory' if p.is_dir() else 'file') for p in targets]
    result=dict(time=datetime.now().astimezone().isoformat(),status='planned',targets=rows,total_bytes=sum(r['bytes'] for r in rows),
        retained='Original inputs, production sources, experimental scripts, reports, timing/experiment/input-hash and comparison summaries. Other optimization runs and archives untouched.')
    (HERE/'cleanup-plan.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(status=result['status'],targets=len(rows),gib=result['total_bytes']/1024**3),ensure_ascii=False),flush=True)
    if not args.apply:return
    before={drive:shutil.disk_usage(drive).free for drive in ('C:/','D:/')}
    failed=[]
    for p in targets:
        try:
            if p.is_dir():shutil.rmtree(p)
            else:p.unlink()
        except OSError as error:
            failed.append(dict(path=str(p),error=str(error)))
    remaining=[str(p) for p in targets if p.exists()]
    assert set(remaining)<={r['path'] for r in failed}
    removed=[r for r in rows if r['path'] not in remaining]
    result.update(status='completed_with_remaining' if remaining else 'completed',remaining=remaining,errors=failed,
        removed_bytes=sum(r['bytes'] for r in removed),removed_count=len(removed),
        free_before=before,free_after={drive:shutil.disk_usage(drive).free for drive in before})
    (HERE/'cleanup-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    detail='\n'.join(f"| {r['path']} | {r['bytes']/1024**2:.2f} |" for r in rows)
    text=f'''# 流水调度运行产物清理记录

完成时间：{result['time']}。用户明确要求保留优化原因和计时后清理运行结果。三对完整对照已通过，先保存汇总再删除。

删除{len(removed)}项，共{result['removed_bytes']/1024**3:.3f}GiB可统计逻辑文件大小；磁盘实际变化受同期系统活动影响，不与逻辑大小等同。未完成目标：{json.dumps(failed,ensure_ascii=False)}。拒绝访问目录的大小无法可靠统计，未将其视为已删除或空目录；未擅自修改Windows访问权限。

保留原始案例、生产源码、实验脚本、任务书、关口报告、六轮timing/experiment和输入摘要、小型差分及资源汇总。未处理其他优化的运行目录、FDNA复制B归档或网页嵌入数据。删除前确认路径位于指定范围、无受版本管理源码、无可见持有的Run锁；删除成功项逐项确认不存在，访问失败项如实列出。

本次删除包括六份完整ZIP及对应展开流水运行、临时冻结副本和原始进程采样/日志。旧报告所称完整产物“已保留/可读取”现为历史状态；现有计时和通过摘要不替代原始完整证据。需要重新逐文件核验时须重新运行。

| 删除目标 | 文件大小/MiB |
| --- | ---: |
{detail}
'''
    (HERE/'清理记录.md').write_text(text,encoding='utf-8')
    print(json.dumps(dict(status=result['status'],removed=len(removed),gib=result['removed_bytes']/1024**3,remaining=remaining,free_after=result['free_after']),ensure_ascii=False),flush=True)
if __name__=='__main__':main()
