"""Read saved input and private knowledge; independently replay exact OWL evidence."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import argparse,json
from unittest.mock import patch
from task_flow.physical_candidates import verify
from design.owl_scene import scene_uri
from fdna.structure import digest

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--case',type=Path,required=True);a=p.parse_args()
    case=a.case.resolve()
    saved=json.loads((case/'evidence/inference.json').read_text(encoding='utf-8'))
    raw=json.loads((case/'input/equipment_input.json').read_text(encoding='utf-8'))
    assert raw==saved['input_snapshot'],'Saved inference does not belong to current input'
    with patch('design.knowledge.ROOT',case),patch('design.knowledge.KNOWLEDGE_ROOT',case/'knowledge'):
        audit=verify(saved)
    services=0
    if (case/'generated/members.json').exists():
        # Rebuild service/member identities from verified facts, not from the answer key.
        rows=[dict(id=r['id'],physical_id=r['physical_id'],role=r['role'],kind={'insight':'R','coordination':'D','manifestation':'A'}[r['role']],capabilities=r['proven_capabilities']) for r in saved['role_entries']]
        for e in raw['equipment']:
            if 'urn:partial-equipment-attributes:v1:ForwardingDevice' in saved['owl_reasoning']['types'].get(str(scene_uri('artifact',e['id'])),[]):
                rows.append(dict(id='service-candidate-'+digest([e['id'],'communication_forwarding'])[:24],physical_id=e['id'],role='coordination',kind='C',capabilities=[]));services+=1
        keys=('id','physical_id','role','kind','capabilities')
        expected=json.loads((case/'generated/members.json').read_text(encoding='utf-8'))
        assert sorted([{k:r[k] for k in keys} for r in rows],key=lambda r:r['id'])==sorted([{k:r[k] for k in keys} for r in expected],key=lambda r:r['id'])
    print(json.dumps({'case':str(case),'independent_replay':audit,'transport_services_reconstructed':services,'planning':'not_run'},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
