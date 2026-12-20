"""List archive inputs from this controller's accepted native publication.

Legacy callers still parse the native report. Publication metadata only avoids
that listing parse; the source consumer still reads/reconstructs native facts.
"""
from dataclasses import dataclass
from pathlib import Path
import os

from fdna.formation_source import parse,file_hash,require,within
from fdna.formation_publication import verify

SUFFIXES=('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl')

@dataclass(frozen=True)
class ArchiveInputs:
    names:tuple
    bindings:tuple=()
    mode:str='original_report'
    publication_sha256:str|None=None
    fallback_reason:str|None=None

def original_members(native):
    report=parse((Path(native)/'team_report.json').read_bytes())
    names=['team_report.json','summary.md']
    for i in range(1,len(report['analyses'])+1):
        names.extend(f'analysis-{i:03d}-'+name for name in SUFFIXES)
    return names

def _committed_inputs(run,native,task,consumer_output):
    run=Path(run).resolve();native=Path(native).resolve();revision=native.parent
    require(Path(consumer_output).resolve().is_relative_to(run/'stages'),'archive consumer is outside current Run')
    owner=parse((run/'lock_owner.json').read_bytes())
    require(owner['state']=='held' and owner['pid']==os.getpid(),'current controller writer lock required')
    authority=run/'commit.json';commit=parse(authority.read_bytes());stage=f'task/{task}/native'
    pointer=commit['stages'][stage]
    require(within(run,pointer['revision'])==revision and native==revision/'payload','native revision identity differs')
    publication_path=revision/'publication_manifest.json'
    require(file_hash(publication_path)==pointer['publication_sha256'],'native publication identity differs')
    publication=verify(revision,['acceptance.json',*pointer['required']])
    acceptance=parse((revision/'acceptance.json').read_bytes())
    from workflow_tools.formation_runtime import VERSION
    require(acceptance['format_version']==VERSION,'unsupported native acceptance')
    require(acceptance['stage']==stage and acceptance['run_id']==commit['run_id']
        and acceptance['revision']==pointer['revision'],'native acceptance identity differs')
    require(acceptance['status'] in ('completed','completed_with_warnings'),'native not accepted')
    for key in ('signature','required','status','warnings'):
        require(acceptance[key]==pointer[key],'native acceptance differs: '+key)
    required=pointer['required'];files=publication['files']
    require(set(publication['required'])==set(required)|{'acceptance.json'},'native publication coverage differs')
    names=['team_report.json','summary.md']
    found=[name.removeprefix('payload/') for name in required if name.startswith('payload/analysis-')]
    require(len(found)%len(SUFFIXES)==0 and len(found)==len(set(found)),'incomplete or duplicate native evidence')
    for i in range(1,len(found)//len(SUFFIXES)+1):
        names.extend(f'analysis-{i:03d}-'+name for name in SUFFIXES)
    require(set(found)==set(names[2:]),'native evidence indices or names differ')
    require(all('payload/'+name in required and 'payload/'+name in files for name in names),'native evidence not committed')
    require({name.removeprefix('payload/') for name in files if name.startswith('payload/analysis-')}==set(found),
        'undeclared native evidence')
    current=parse(authority.read_bytes())
    require(current['run_id']==commit['run_id'] and current['stages'].get(stage)==pointer,'native authority changed during listing')
    require(file_hash(publication_path)==pointer['publication_sha256'],'native publication changed during listing')
    bindings=tuple((name,files['payload/'+name]['sha256'],files['payload/'+name]['bytes']) for name in names)
    return ArchiveInputs(tuple(names),bindings,'committed_manifest',pointer['publication_sha256'])

def archive_inputs(native,*,task,run=None,consumer_output=None):
    if run is None:return ArchiveInputs(tuple(original_members(native)))
    try:return _committed_inputs(run,native,task,consumer_output)
    except (ValueError,KeyError,TypeError,OSError,AttributeError) as error:
        # Ineligible metadata never becomes permission to omit report parsing.
        return ArchiveInputs(tuple(original_members(native)),fallback_reason=type(error).__name__+': '+str(error))

def verify_archived_inputs(selection,entries):
    for name,digest,size in selection.bindings:
        actual=entries['feasibility/'+name]
        require(actual['sha256']==digest and actual['bytes']==size,'archived native input differs from committed publication: '+name)
