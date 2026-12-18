"""Strict JSON error parity and lossless opt-in business report formatting."""
from copy import deepcopy
import json,math,unittest
from fdna.formation_source import parse,require
from fdna.workflow_common import dumps
from task_flow.team_feasibility import serialize_report
from workflow_tools.run_formation_analysis import configuration_binding,preflight
from tests.test_formation_pre_run import config,stages

def original(raw):
    def pairs(items):
        result={}
        for k,v in items:
            require(k not in result,'duplicate JSON key: '+k);result[k]=v
        return result
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda x:require(False,'nonfinite JSON: '+x))
def outcome(fn,raw):
    try:return ('ok',fn(raw))
    except Exception as e:return ('error',type(e).__name__,str(e))
class BusinessJSONTests(unittest.TestCase):
    def test_strict_error_type_message_and_first_error(self):
        inputs=['{}','[]','{"a":1,"a":2}','{"a":1,"b":2,"a":3,"b":4}',
            '{"a":1,"a":2,"nested":{"z":1,"z":2}}','{"a":1,"a":NaN}',
            '{"a":NaN}','{"a":Infinity}','{"a":-Infinity}',
            '{"a":1,"\\u0061":2}','{"中文":1,"中文":2}',
            '{"a":1,"a":2,','[1,2,]','{"x":1e400}',b'\xef\xbb\xbf{"x":1}',b'{"x":"\xff"}']
        for raw in inputs:
            with self.subTest(raw=raw):self.assertEqual(outcome(parse,raw),outcome(original,raw))
    def test_valid_input_preserves_values_types_and_object_order(self):
        value={'z':[None,True,False,-0.,1,1.25,2**62],'a':{'unicode':'中\n"\\文','empty':{},'items':[]}}
        raw=json.dumps(value,ensure_ascii=False)
        a,b=original(raw),parse(raw);self.assertEqual(a,b);self.assertEqual(list(a),list(b))
        self.assertEqual(math.copysign(1,b['z'][3]),-1);self.assertIs(type(b['z'][4]),int)
    def test_default_and_compact_native_report_have_identical_objects(self):
        report={'candidates':{'链1':{'steps':['R','D','A'],'values':[0.,-0.,37.5]}},'x':'保留  字符串内部空格\n换行'}
        before=deepcopy(report);default=serialize_report(report);compact=serialize_report(report,compact=True)
        self.assertEqual(default,json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        self.assertEqual(parse(default),parse(compact));self.assertLess(len(compact),len(default));self.assertEqual(before,report)
    def test_bundle_dump_defaults_and_nonfinite_policy_are_unchanged(self):
        x={'a':[1,2,3],'s':'  inside  '}
        self.assertEqual(dumps(x),json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
        self.assertEqual(parse(dumps(x)),parse(dumps(x,compact=True)))
        for compact in (False,True):
            with self.assertRaises(ValueError):dumps({'x':float('nan')},compact=compact)
    def test_formatting_flag_is_bound_only_to_its_producers(self):
        old=config();new=deepcopy(old);new['compact_business_json']=True
        changed={s for s in stages() if configuration_binding(old,s)!=configuration_binding(new,s)}
        expected={'input_preflight',*(s for s in stages() if s.endswith('/native') or s.endswith('/score'))}
        self.assertEqual(changed,expected)
        for flag in (1,'true',None):
            bad=deepcopy(old);bad['compact_business_json']=flag
            with self.assertRaisesRegex(ValueError,'flag must be boolean'):preflight(bad)
if __name__=='__main__':unittest.main()
