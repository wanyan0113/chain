"""Portable recovery FDNA snapshots with bounded reads and semantic replay."""
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, BadZipFile

from design.knowledge import read_knowledge_json
from .model import ModelError
from .structure import digest

VERSION='recovery-fdna-bundle-1.0'
FORMATS={'recovered-plan-fdna-report-1.0':'selected_recovery',
         'timed-fdna-comparison-report-1.0':'timed_comparison'}
LIMITS={'manifest.json':64*1024,'recovery.json.gz':32*1024*1024,
        'report.json':8*1024*1024,'review.json':2*1024*1024,'README.txt':16*1024}
SOURCE_LIMIT=96*1024*1024
ROOT=Path(__file__).resolve().parents[1]
IMPLEMENTATION=('fdna/engine.py','fdna/model.py','fdna/recovered_plan_fdna.py',
                'fdna/timed_fixed_baseline.py','fdna/timed_fdna_comparison.py',
                'task_flow/failure_recovery.py','task_flow/failure_recovery_verify.py')


def require(ok,message):
    if not ok:raise ModelError(message)


def checksum(raw):return hashlib.sha256(raw).hexdigest()


def encode(value):return json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False).encode('utf8')


def implementation():return {name:checksum((ROOT/name).read_bytes()) for name in IMPLEMENTATION}


def source(raw):
    try:
        with gzip.GzipFile(fileobj=BytesIO(raw),mode='rb') as stream:plain=stream.read(SOURCE_LIMIT+1)
        require(len(plain)<=SOURCE_LIMIT,'源报告解压后超出上限')
        return read_knowledge_json(plain.decode('utf-8-sig'))
    except (OSError,EOFError,UnicodeError) as exc:raise ModelError('源报告压缩内容无效') from exc


def pack(recovery_gzip,report):
    require(isinstance(report,dict) and report.get('format_version') in FORMATS,'不支持此报告类型')
    recovery=source(recovery_gzip)
    require(digest(recovery)==report['recovery_sha256'],'源恢复报告与结果不一致')
    require(report['result_sha256']==digest({k:v for k,v in report.items() if k!='result_sha256'}),'报告摘要错误')
    payload={'recovery.json.gz':recovery_gzip,'report.json':encode(report),'review.json':encode(report['review']),
             'README.txt':('Recovery FDNA snapshot.\n'
                           'Run from the project root:\n'
                           'python -B -m workflow_tools.recovery_fdna_bundle verify --bundle snapshot.zip --output audit.json\n'
                           'The verifier checks file hashes, source bindings and recalculates the report.\n'
                           'Pending reports remain pending; simulation approvals are not empirical evidence.\n').encode('utf8')}
    for name,raw in payload.items():require(len(raw)<=LIMITS[name],name+'超出归档范围')
    payload['manifest.json']=encode(dict(format_version=VERSION,kind=FORMATS[report['format_version']],
                                          files={name:dict(sha256=checksum(raw),bytes=len(raw)) for name,raw in payload.items()},
                                          recovery_sha256=report['recovery_sha256'],result_sha256=report['result_sha256'],
                                          implementation=implementation()))
    stream=BytesIO()
    with ZipFile(stream,'w',ZIP_DEFLATED) as archive:
        for name,raw in payload.items():archive.writestr(name,raw)
    return stream.getvalue()


def inspect(raw):
    require(isinstance(raw,bytes) and len(raw)<=40*1024*1024,'归档包超出范围')
    try:
        with ZipFile(BytesIO(raw)) as archive:
            names=archive.namelist()
            require(len(names)==len(set(names)) and set(names)==set(LIMITS),'归档文件重复、缺失或含未知路径')
            payload={}
            for info in archive.infolist():
                require(info.file_size<=LIMITS[info.filename],'归档解压后超出范围')
                with archive.open(info) as stream:value=stream.read(LIMITS[info.filename]+1)
                require(len(value)<=LIMITS[info.filename],'归档读取超出范围')
                payload[info.filename]=value
    except (BadZipFile,RuntimeError,EOFError) as exc:raise ModelError('归档包无效') from exc
    manifest=read_knowledge_json(payload['manifest.json'].decode('utf8'))
    require(isinstance(manifest,dict) and set(manifest)=={'format_version','kind','files','recovery_sha256','result_sha256','implementation'}
            and manifest['format_version']==VERSION,'归档清单版本或字段错误')
    require(isinstance(manifest['files'],dict) and set(manifest['files'])==set(LIMITS)-{'manifest.json'},'清单文件集合错误')
    for name,meta in manifest['files'].items():
        require(meta==dict(sha256=checksum(payload[name]),bytes=len(payload[name])),name+'完整性检查失败')
    report=read_knowledge_json(payload['report.json'].decode('utf8'))
    review=read_knowledge_json(payload['review.json'].decode('utf8'))
    recovery=source(payload['recovery.json.gz'])
    require(report.get('format_version') in FORMATS and manifest['kind']==FORMATS[report['format_version']],'报告类型与清单不符')
    require(report['review']==review,'独立审查文件与报告内记录不一致')
    require(digest(recovery)==manifest['recovery_sha256']==report['recovery_sha256'],'来源绑定失败')
    require(report['result_sha256']==manifest['result_sha256']==digest({k:v for k,v in report.items() if k!='result_sha256'}),'结果摘要失败')
    require(isinstance(manifest['implementation'],dict) and set(manifest['implementation'])==set(IMPLEMENTATION),'计算实现记录不完整')
    return dict(recovery=recovery,report=report,manifest=manifest)


def verify(raw):
    snapshot=inspect(raw);report=snapshot['report']
    if report['format_version']=='recovered-plan-fdna-report-1.0':
        from .recovered_plan_fdna import verify as replay
    else:
        from .timed_fdna_comparison import verify as replay
    audit=replay(snapshot['recovery'],report)
    return dict(status='passed',bundle_format=VERSION,report_status=report['status'],
                source_sha256=report['recovery_sha256'],result_sha256=report['result_sha256'],recomputation=audit,
                implementation_matches=snapshot['manifest']['implementation']==implementation(),
                implementation_scope='recorded file hashes; replay uses the current local implementation')
