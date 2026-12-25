"""Internal scoring audit binding. No CLI or change to the default controller.

Use under the controller's exclusive Run lock, on a dedicated audit Run.
Only the controller publishes. Replay jobs run serially after the scoring barrier.
"""
from pathlib import Path

from fdna.formation_source import file_hash, parse, require, within
from fdna.formation_publication import verify
from . import score_audit as audit
from .formation_runtime import Runtime, atomic_json, ProcessStateUncertain


def identity():
    root = Path(__file__).resolve().parents[1]
    files = [*sorted((root/'task_flow').glob('*.py')),
             *sorted((root/'workflow_tools').glob('score_audit*.py')),
             *(root/'workflow_tools'/name for name in (
                 'formation_native.py','formation_pipeline.py','formation_pipeline_state.py','formation_runtime.py','formation_process.py',
                 'run_formation_analysis.py'))]
    return audit.fingerprint({p.relative_to(root).as_posix():file_hash(p) for p in files})


def pointer(row):
    return dict(revision=row['revision'], publication_sha256=row['publication_sha256'])


def business_scope(config,until):
    require(until in (None,'joint_network'),'unknown endpoint')
    expected = {f'task/{t}/{s}' for t in config['tasks'] for s in ('native','score')} | {'input_preflight','joint_network'}
    if until is None:
        expected.update({'source_package','capability_facts','task_output_structure','se_generation',
                              'fit_inputs','fit_and_publish','final_report',
                              'interactive_point' if 'interactive_query' in config else 'dependency_scan'})
    return expected


class AuditRuntime(Runtime):
    """Use the ordinary stage commit and recovery path with an extra final gate."""

    def __init__(self, root, config, limits, *, resume=False, defer=False, until=None):
        require(isinstance(config['tasks'],list),'task list required')
        tasks = list(config['tasks'])
        require(tasks and all(isinstance(t,str) and t and t not in ('.','..') and
                not set(t).intersection('/\\:') for t in tasks) and len(set(tasks))==len(tasks),
                'invalid audit tasks')
        require(set(limits)=={'attempts','seconds','memory_bytes'} and
                all(type(x) is int and x>0 for x in limits.values()) and
                limits['attempts']>=len(tasks),'invalid audit limits')
        super().__init__(root,config['experiment_id'],resume=resume)
        self.config = config
        self.tasks = tuple(tasks)
        self.limits = dict(limits)
        self.scope = {f'task/{t}/{s}' for t in tasks for s in ('native','score')}
        self.work = self.root/'audit-v1.1'
        self.ledger = self.work/'ledger.json'
        self.contract_id = dict(version='score-audit-1.1', run_id=self.commit['run_id'],
            config_hash=audit.fingerprint(config), tasks=tasks, limits=dict(limits),
            checks=['S-11','S-12'], code=identity())
        self.contract_id['endpoint'] = until or ('interactive_point' if 'interactive_query' in config else 'full')
        self.expected = business_scope(config,until) | {'score_audit'}
        if not defer:
            self.activate(resume)

    def activate(self,resume):
        """Call only after the controller has refreshed authority under its Run lock."""
        require(self.contract_id['run_id']==self.commit['run_id'],'audit Run changed')
        if resume:
            require('score_audit' in self.commit,'cannot change Run mode')
            self._check()
            if 'score_audit' in self.commit['stages']:
                self._payload('score_audit',['evidence.json'],committed=True)
        else:
            require(not self.authority.exists(),'audit Run already initialized')
            job = audit.AuditJob(self.limits['memory_bytes'])
            job.close()
            self._save(dict(plan=self.contract_id, ledger=None, pending=None))

    def _save(self,state):
        new = dict(self.commit,score_audit=state,final=None)
        atomic_json(self.authority,new)
        self.commit=new

    def _check(self):
        require(parse(self.authority.read_bytes())==self.commit,'Run authority changed')
        state = self.commit['score_audit']
        require(state['plan']==self.contract_id and identity()==self.contract_id['code'] and
                audit.fingerprint(self.config)==self.contract_id['config_hash'],'audit plan changed')
        if state['pending'] is not None:
            raise ProcessStateUncertain('audit attempt unsettled')
        if state['ledger'] is None:
            require(not self.work.exists() and 'score_audit' not in self.commit['stages'],
                    'unbound audit workspace')
            return
        book = parse(self.ledger.read_bytes())
        if book['reservation'] is not None:
            raise ProcessStateUncertain('audit reservation unsettled')
        require(file_hash(self.ledger)==state['ledger'],'audit ledger changed')

    def _payload(self,name,needed,*,committed=False):
        stages=self.commit['stages']
        require(name in stages and (committed or self.used.get(name)==stages[name]),
                'missing authority: '+name)
        row=stages[name]
        require(row['revision'].rsplit('/',1)[0]=='stages/'+name,
                'wrong committed revision: '+name)
        folder=within(self.root,row['revision'])
        require(file_hash(folder/'publication_manifest.json')==row['publication_sha256'] and
                set(needed)<=set(row['required']),'missing bound evidence: '+name)
        verify(folder,['acceptance.json',*row['required']])
        receipt=parse((folder/'acceptance.json').read_bytes())
        require(receipt['run_id']==self.commit['run_id'] and receipt['stage']==name and
                receipt['revision']==row['revision'] and receipt['signature']==row['signature'] and
                receipt['status']==row['status'] and row['status'] in ('completed','completed_with_warnings')
                and receipt['required']==row['required'] and receipt['warnings']==row['warnings'],
                'stage authority differs: '+name)
        return folder/'payload'

    def _native(self,task):
        parent=f'task/{task}/native'
        native=self._payload(parent,['payload/team_report.json'])
        path=native/'team_report.json'
        digest=file_hash(path)
        report=parse(path.read_bytes())
        tasks=report['input_snapshot']['scene']['tasks']
        require(len(tasks)==1 and tasks[0]['target']==task and
                report['independent_verification']['status']=='passed' and report['candidates'],
                'native task or acceptance differs')
        return dict(revision=self.used[parent]['revision'],sha256=digest)

    def scoring_inputs(self, task, inputs):
        # Pipeline reconciliation, stage acceptance and reuse must see exactly
        # the same signature. The parent exists only when this callback runs.
        def bound():
            self._check()
            require(task in self.tasks,'unplanned score')
            return dict(business=inputs(),audit_plan=audit.fingerprint(self.contract_id),
                        source=self._native(task))
        return bound

    def _bindings(self):
        self._check()
        require(self.scope=={n for n in self.used if n.startswith('task/') and
                n.endswith(('/native','/score'))},'planned scoring coverage differs')
        bindings={}
        for task in self.tasks:
            parent=f'task/{task}/native'
            name=f'task/{task}/score'
            binding=self._native(task)
            score=self._payload(name,['payload/'+n+'.json' for n in (
                'member-metrics','raw_metrics','evaluation','verification','source_binding','audit_events','candidates')])
            signature=self.used[name]['signature']
            require(signature['parents'].get(parent)==pointer(self.used[parent]) and
                    signature['inputs']['audit_plan']==audit.fingerprint(self.contract_id) and
                    signature['inputs']['source']==binding and
                    parse((score/'source_binding.json').read_bytes())['native_report_sha256']==binding['sha256'],
                    'score source differs')
            require(parse((score/'verification.json').read_bytes())['status']=='passed',
                    'business verification missing')
            bindings[task]=binding
        contract=audit.plan(self.contract_id,bindings,self.limits)
        contract['business_revisions']={name:pointer(self.used[name]) for name in sorted(self.scope)}
        return contract

    def _data(self,task):
        score=within(self.root,self.used[f'task/{task}/score']['revision'])/'payload'
        rows={key:parse((score/(name+'.json')).read_bytes()) for key,name in
              [('registry','member-metrics'),('raw_metrics','raw_metrics'),('evaluation','evaluation')]}
        event=parse((score/'audit_events.json').read_bytes())
        require(event==dict(task=task,revision=self.used[f'task/{task}/score']['revision'],
                native_sha256=file_hash(within(self.root,self.used[f'task/{task}/native']['revision'])/'payload/team_report.json'),
                run_id=self.commit['run_id'],code=self.contract_id['code'],spans=event.get('spans')),
                'score event identity differs')
        return rows,event['spans']

    def _snapshot(self):
        contract=self._bindings()
        return dict(plan=self.contract_id,inputs=contract['inputs'],stages=contract['business_revisions'])

    def _evidence(self,contract):
        book=parse(self.ledger.read_bytes())
        require(book['contract']==contract and book['reservation'] is None,'audit contract differs')
        rows=book['attempts']
        latest={r['task']:r for r in rows}
        require(set(latest)==set(self.tasks),'audit obligations incomplete')
        for task,row in latest.items():
            values,events=self._data(task)
            require(row['S-11']==row['S-12']==row['status']=='passed' and
                    row['difference'] is None and row['reason']=='completed' and
                    row['active_processes']==row['exit_code']==0 and
                    row['official_hash']==audit.fingerprint(values) and row['events']==events and
                    row['binding']==contract['inputs'][task],'unbound audit evidence')
        return dict(snapshot=self._snapshot(),ledger_sha256=file_hash(self.ledger),attempts=rows)

    def audit_scores(self):
        contract=self._bindings()
        state=self.commit['score_audit']
        if state['ledger'] is None:
            audit.initialize(self.work,contract)
            self._save(dict(state,ledger=file_hash(self.ledger)))
        book=parse(self.ledger.read_bytes())
        require(book['contract']==contract,'audit source revision changed')
        latest={r['task']:r for r in book['attempts']}
        for task in self.tasks:
            self._check()
            if task in latest and latest[task]['status']=='passed':
                continue
            values,events=self._data(task)
            source=within(self.root,contract['inputs'][task]['revision'])/'payload/team_report.json'
            state=self.commit['score_audit']
            self._save(dict(state,pending=dict(task=task,prior=state['ledger'])))
            row=audit.replay(self.work,contract,task,source,values,events)
            self._save(dict(state,ledger=file_hash(self.ledger)))
            require(row['status']=='passed','additional scoring audit '+row['status'])

        def action(folder):
            evidence=self._evidence(contract)
            require(audit.delivery(self.work,contract,'passed')['audit']=='passed','audit incomplete')
            atomic_json(folder/'evidence.json',evidence)
            return ['evidence.json'],[]

        return self.stage('score_audit',sorted(self.scope),self._snapshot,action)

    def finish(self,required_stages,conclusion):
        required_stages=list(required_stages)
        require(len(set(required_stages))==len(required_stages) and set(required_stages)==self.expected,
                'endpoint stage obligations differ')
        contract=self._bindings()
        folder=self._payload('score_audit',['evidence.json']).parent
        evidence=parse((folder/'evidence.json').read_bytes())
        require(self.used['score_audit']['signature']['inputs']==self._snapshot() and
                evidence==self._evidence(contract),'audit evidence differs')
        require(audit.delivery(self.work,contract,'passed')['audit']=='passed','audit not satisfied')
        return super().finish(required_stages,conclusion)
