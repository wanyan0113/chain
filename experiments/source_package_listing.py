"""Isolated package-listing experiment; production package remains unchanged.

Only an exact committed native publication is eligible for manifest listing.
Unavailable/ineligible metadata takes the original full-report listing path.
This reuses file identities, not an independent execution/capacity verdict.
"""
from pathlib import Path
from textwrap import dedent
import inspect

from fdna.formation_source import parse,file_hash,require,within
from fdna.formation_publication import verify

SUFFIXES=('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl')

def original_members(native):
    report=parse((Path(native)/'team_report.json').read_bytes())
    names=['team_report.json','summary.md']
    for i in range(1,len(report['analyses'])+1):
        names.extend(f'analysis-{i:03d}-'+name for name in SUFFIXES)
    return names

def committed_members(run,native,task):
    run=Path(run).resolve();native=Path(native).resolve();revision=native.parent
    commit=parse((run/'commit.json').read_bytes());stage=f'task/{task}/native'
    pointer=commit['stages'][stage]
    require(within(run,pointer['revision'])==revision and native==revision/'payload','native revision identity differs')
    require(file_hash(revision/'publication_manifest.json')==pointer['publication_sha256'],'native publication identity differs')
    publication=verify(revision,['acceptance.json',*pointer['required']])
    acceptance=parse((revision/'acceptance.json').read_bytes())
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
    # Refuse extra published evidence outside the semantic required list.
    require({name.removeprefix('payload/') for name in files if name.startswith('payload/analysis-')}==set(found),
        'undeclared native evidence')
    return names

OLD_BLOCK="""        report=parse((Path(native)/'team_report.json').read_bytes())
        names=['team_report.json','summary.md']
        for i in range(1,len(report['analyses'])+1):
            names.extend(f'analysis-{i:03d}-'+n for n in ('knowledge_snapshot.json','reasoning_input.ttl','reasoning_result.ttl'))
        del report"""

def candidate_package(run,records,*,frozen_source=None):
    """Clone only package's member-listing block inside this process."""
    from workflow_tools import formation_native as production
    source=dedent(inspect.getsource(production.package)) if frozen_source is None else dedent(frozen_source)
    require(source.count(OLD_BLOCK)==1,'production package listing changed; re-review experiment')
    def listing(native,task):
        try:
            names=committed_members(run,native,task)
        except (ValueError,KeyError,TypeError,OSError,AttributeError) as error:
            records.append(dict(task=task,mode='original_fallback',reason_type=type(error).__name__,reason=str(error)))
            return original_members(native)
        records.append(dict(task=task,mode='committed_manifest',outputs=names))
        return names
    modified=source.replace(OLD_BLOCK,'        names=_experiment_listing(native,task)')
    namespace=dict(production.__dict__,_experiment_listing=listing)
    exec(compile(modified,'<isolated-source-package-listing>','exec'),namespace)
    return namespace['package'],source,modified
