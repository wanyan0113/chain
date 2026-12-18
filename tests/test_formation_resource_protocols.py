from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from design.engine import network_conflicts
from task_flow.joint_resources_verify import audit_legacy_resources
from workflow_tools.formation_native import joint
from fdna.formation_source import parse,file_hash
from fdna.workflow_common import dumps,write_bundle


def scene_and_chains():
    def artifact(name,uid):return dict(id=name,capacity=1,inventory=2,consumable=True,cooldown_s=0,attributes=dict(physical_id=uid))
    scene=dict(artifacts=[artifact('D','uid-1'),artifact('A','uid-1'),artifact('R','uid-2')],
        resource_groups=[dict(id='group',artifacts=['D','R'],capacity=1)],dependencies=[],
        policies=dict(physical_resource_mode='shared_equipment_v1',network_search_method='branch_and_bound',
            max_network_combinations=100,max_network_search_nodes=100,article_table10=False,cost_unit='test'))
    def chain(cid,task,alias,start,end,score):return dict(id=cid,candidate_id=cid,task=task,start_s=start,end_s=end,score=score,
        metrics=dict(cost=1),resource_feasibility='passed',plan=dict(members={'role':[alias]},resource_usage=[dict(artifact=alias,capacity=1,inventory=1,start_s=start,end_s=end)]))
    return scene,chain


class ResourceProtocolTests(unittest.TestCase):
    def test_unsupported_downstream_protocol_is_rejected_before_work(self):
        from workflow_tools.run_formation_analysis import execute
        with self.assertRaisesRegex(ValueError,'supports --until joint_network only'):
            execute({},dict(downstream_capacity_supported=False))

    def test_independent_reservation_audit_matches_existing_checker(self):
        scene,chain=scene_and_chains()
        samples=[
            [chain('1','t1','D',0,1,1),chain('2','t2','A',0,1,1)],
            [chain('1','t1','D',0,1,1),chain('2','t2','R',0,1,1)],
            [chain('1','t1','D',0,1,1),chain('2','t2','A',1,2,1)],
            [chain('1','t1','D',0,0,1),chain('2','t2','A',0,1,1)],
            [chain(str(i),'t'+str(i),'D',i,i+1,1) for i in range(3)],
        ]
        for chosen in samples:
            with self.subTest(chosen=chosen):
                actual=audit_legacy_resources(chosen,scene)
                self.assertEqual(actual['feasible'],not network_conflicts(chosen,scene))
                self.assertEqual(actual['conflicts'],network_conflicts(chosen,scene))
        invalid=deepcopy(scene);invalid['artifacts'][1]['capacity']=2
        with self.assertRaisesRegex(ValueError,'aliases disagree'):audit_legacy_resources(samples[2],invalid)
        invalid=deepcopy(scene);invalid['policies']['multi_role_capacity']={}
        with self.assertRaisesRegex(ValueError,'cannot replace'):audit_legacy_resources(samples[2],invalid)

    def test_joint_dispatch_preserves_old_constraints_and_independent_audit(self):
        scene,chain=scene_and_chains();scene.update(tasks=[],contexts=[],links=[])
        pools=[[chain('a','job-X','D',0,1,1)],
               [chain('b','job-Y','A',0,1,1),chain('c','job-Y','A',1,2,.5)]]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);natives=[];scores=[]
            for target,pool in zip(('X','Y'),pools):
                s=deepcopy(scene);s['tasks']=[dict(id='job-'+target,target=target)]
                native=root/target/'native';score=root/target/'score'
                write_bundle(native,{'team_report.json':dumps(dict(input_snapshot=dict(scene=s,mapping=dict(communication_model='directed')),
                    candidates={c['id']:c for c in pool},candidate_search_complete=True))})
                write_bundle(score,{'candidates.json':dumps(pool),'source_binding.json':dumps(dict(native_report_sha256=file_hash(native/'team_report.json')))})
                natives.append(native);scores.append(score)
            for mode in ('stateless','incremental_v1'):
                with patch('task_flow.joint_resources_verify.audit_legacy_resources',wraps=audit_legacy_resources) as verifier:
                    joint(['X','Y'],natives,scores,root/mode,100,resource_check=mode)
                    verifier.assert_called_once()
                self.assertEqual(parse((root/mode/'selected_network.json').read_bytes())['network']['chains'],['a','c'])
                self.assertTrue(parse((root/mode/'capacity_audit.json').read_bytes())['feasible'])
