"""Scope and committed-fit consumer checks for single-point initialization."""
from copy import deepcopy
import tempfile,unittest
from pathlib import Path
from workflow_tools.formation_interactive_stage import validate_query,prepare,report
from workflow_tools.run_formation_analysis import configuration_binding,bind_run_definition
from workflow_tools.formation_runtime import Runtime
from tests.test_formation_pre_run import config

def query():return dict(task='mission-Alpha',model='free_delta',group='normal',role='insight',se=37.5,basis='synthetic test')

class InteractiveStageTests(unittest.TestCase):
    def test_invalid_query_is_not_silently_accepted(self):
        validate_query(query())
        for field,value in (('se',True),('se',float('nan')),('se',101),('model','other'),('basis',''),('role','unknown')):
            q=query();q[field]=value
            with self.assertRaises(ValueError):validate_query(q)
        q=query();q['extra']=1
        with self.assertRaises(ValueError):validate_query(q)
    def test_query_changes_bind_only_the_query_and_report_not_fit(self):
        c=config();c['interactive_query']=query();d=deepcopy(c);d['interactive_query']['se']=42.25
        for stage in ('interactive_point','final_report','input_preflight'):
            self.assertNotEqual(configuration_binding(c,stage),configuration_binding(d,stage))
        for stage in ('fit_and_publish','fit_inputs','se_generation','joint_network'):
            self.assertEqual(configuration_binding(c,stage),configuration_binding(d,stage))
    def test_full_and_point_scopes_cannot_resume_into_each_other(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt=Runtime(Path(tmp)/'run','test');c=config();bind_run_definition(rt,c)
            c['interactive_query']=query()
            with self.assertRaises(ValueError):bind_run_definition(rt,c)

if __name__=='__main__':unittest.main()
