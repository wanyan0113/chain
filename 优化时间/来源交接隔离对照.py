"""Create a disposable B tree from a verified runtime. Never edit the live controller."""
import json
from pathlib import Path
import shutil
import sys


def replace(path, before, after):
    raw = path.read_text(encoding='utf-8')
    if raw.count(before) != 1:
        raise ValueError((path, before))
    path.write_text(raw.replace(before, after), encoding='utf-8')


def prepare(runtime, target):
    runtime = runtime.resolve()
    files = json.loads((runtime / 'sources.json').read_bytes())
    target.mkdir(parents=True, exist_ok=False)
    case=json.loads((runtime/'case.json').read_bytes())
    for name in [*files, case['baseline'], 'case.json', 'start.py', 'sources.json']:
        src = (runtime / name).resolve()
        dst = (target / name).resolve()
        if not src.is_relative_to(runtime) or not dst.is_relative_to(target.resolve()):
            raise ValueError(name)
        dst.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src, dst)
    native=target/'workflow_tools/formation_native.py'
    replace(native, '    capacity_binding(bundle)\n', '''    accepted_capacity=capacity_binding(bundle)
''')
    replace(native, "    audit=consumer_verification(bundle,output,'source_package_outer_acceptance')", """    audit=consumer_verification(bundle,output,'source_package_outer_acceptance')
    # Cost of exporting the already accepted subset is included in B.
    snapshot=output.parent/'accepted_projection_input.json'
    snapshot.write_text(dumps(dict(bundle=bundle,capacity=accepted_capacity),compact=True),encoding='utf-8')
    audit['accepted_input_sha256']=file_hash(snapshot)""")
    source=target/'fdna/formation_source.py'
    replace(source, '        bundle = load_bundle(source, workspace, progress)', '''        # Isolated experiment: reuse only the selected subset accepted by this producer.
        parent=Path(source).resolve().parent
        receipt=parse((parent/'source_acceptance.json').read_bytes())
        require(receipt['status']=='passed' and receipt['consumer']=='source_package_outer_acceptance'
                and receipt['source_publication_sha256']==file_hash(Path(source)/'publication_manifest.json'),
                'acceptance publication binding changed')
        raw=(parent/'accepted_projection_input.json').read_bytes()
        require(hashlib.sha256(raw).hexdigest()==receipt['accepted_input_sha256'],'accepted record changed')
        accepted=parse(raw)
        bundle=accepted['bundle']
        for entry in bundle['input_checks'] + bundle['verifier_checks']:
            if entry['status']=='matched':
                require(file_hash(within(workspace,entry['path']))==entry['actual'],'workspace changed')
        require(sorted(bundle['chains'])==receipt['selected_chain_ids'],'selected chain binding changed')''')
    replace(source,"        result['capacity_binding'] = capacity_binding(bundle)","        result['capacity_binding'] = accepted['capacity']")
    replace(source,"        result['checkpoints']['source_validated'] = True","""        result['source_consumer_verification'].update(status='reused', scope='Reuse same-run accepted execution and capacity; no fresh native replay',
            checks=['accepted_subset_digest','current_inputs_and_programs','source_publication_binding'])
        result['checkpoints']['source_validated'] = True""")
    replace(source, 'Native execution and capacity were independently reconstructed.', 'Reused execution and capacity reconstruction from same-run outer acceptance.')
    outputs=target/'fdna/formation_task_outputs.py'
    replace(outputs,"origin['status']=='passed' and origin['consumer']=='capability_facts'",
            "origin['status']=='reused' and origin['consumer']=='capability_facts'")
    controller=target/'workflow_tools/run_formation_analysis.py'
    replace(controller,"return ['source_acceptance.json','native_archive_listing.json'",
            "return ['accepted_projection_input.json','source_acceptance.json','native_archive_listing.json'")
    replace(controller,"expected='skipped' if production_fast and stage!='capability_facts' else 'passed'",
            "expected='reused' if stage=='capability_facts' else 'skipped'")
    replace(controller,"            text.append('| 后续FDNA消费者：'", """            if record['status']=='reused':
                detail='同轮已验收数据复用，未再次重建链和容量'
            text.append('| 后续FDNA消费者：'""")
    replace(controller,"        for row in source_layers['fdna_consumer_rechecks']:", """        text.append('实验 B：能力事实提取复用本次来源包验收的链和容量，未独立重放；保留独立投影核对。')
        for row in source_layers['fdna_consumer_rechecks']:""")
    for path in [controller,outputs,native,source]:
        compile(path.read_bytes(),str(path),'exec')


if __name__=='__main__':
    prepare(Path(sys.argv[1]),Path(sys.argv[2]))
