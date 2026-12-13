"""Fixed canonical bytes and SHA-256 vectors, not generated expected hashes."""
import hashlib
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from task_flow.capacity_canonical import canonical_bytes, digest, loads


class CapacityCanonicalTests(unittest.TestCase):
    def test_repeated_escaped_unicode_and_many_distinct_keys_match_json_bytes(self):
        for count in (0,1,17,300):
            payload={'rows':[{'能力"\\\n':i,'other':None,'active':True} for i in range(count)],
                'unique':{f'字段-{i}':str(i) for i in range(count)}}
            expected=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
            self.assertEqual(canonical_bytes(payload),expected)

    def test_encoder_instance_is_reused_without_caching_keys_or_values(self):
        import task_flow.capacity_canonical as module
        calls=[];instances=[];original=json.JSONEncoder
        def encoder(**kwargs):
            instance=original(**kwargs);instances.append(instance)
            def encode(value):
                calls.append(value);return instance.encode(value)
            return SimpleNamespace(encode=encode)
        with patch.object(module,'json',SimpleNamespace(JSONEncoder=encoder)):
            first=canonical_bytes({'rows':[{'same':i} for i in range(100)]})
            self.assertEqual(len(instances),1)
            self.assertEqual(calls,['rows']+['same']*100)
            calls.clear()
            second=canonical_bytes({'rows':[{'same':999}]})
            self.assertEqual(calls,['rows','same'])
            self.assertEqual(len(instances),2)
            calls.clear()
            canonical_bytes({'rows':[{'same':'again'},{'same':'again'}]})
            self.assertEqual(calls,['rows','same','again','same','again'])
            self.assertEqual(len(instances),3)
        self.assertNotEqual(first,second)
        self.assertIn(b'999',second)

    def test_subclass_keys_keep_original_encoding_and_invalid_keys_still_fail(self):
        class Key(str):pass
        self.assertEqual(canonical_bytes({Key('key'):1}),b'{"key":1}')
        with self.assertRaisesRegex(ValueError,'JSON object keys must be strings'):canonical_bytes({1:'invalid'})

    def test_fixed_vectors(self):
        vectors = [
            ('{}', b'{}', '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a'),
            (' {"b":2,"a":1} ', b'{"a":1,"b":2}', '43258cff783fe7036d8a43033f830adfc60ec037382473548ac742b888292777'),
            ('{"amount":1e0}', b'{"amount":1}', 'c2b11e657e12fd177359627ca89412018e2274d0873cfbfcf1fc50f685582e9e'),
            ('{"start_ms":0,"end_ms":1000}', b'{"end_ms":1000,"start_ms":0}', '17238a3825c4b33eed97bc36514bf899c3380f6ebdca4b1f278b32daa80444d4'),
            ('{"via":["C2","C1"]}', b'{"via":["C2","C1"]}', '3aba592b68b24bdfdd9c71d6f56787e19ad55f51ac6d5d0920212c40830b07c8'),
        ]
        for text, expected, sha in vectors:
            actual = canonical_bytes(loads(text))
            self.assertEqual(actual, expected)
            self.assertEqual(hashlib.sha256(actual).hexdigest(), sha)

    def test_decimal_equivalence_and_precision(self):
        self.assertEqual(canonical_bytes(loads('{"amount":1.00}')), canonical_bytes(loads('{"amount":1}')))
        self.assertEqual(canonical_bytes(loads('{"amount":"1.000"}')), b'{"amount":1}')
        value = '{"amount":0.123456789012345678901234567890123456789}'
        self.assertEqual(canonical_bytes(loads(value)), value.encode())

    def test_invalid_inputs(self):
        for text in ['{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}']:
            with self.assertRaises(ValueError): loads(text)
        for value in [{'start_ms': 0.5}, {'start_ms': -1}, {'amount': 0.1}]:
            with self.assertRaises(ValueError): canonical_bytes(value)

    def test_null_absent_and_order(self):
        self.assertNotEqual(digest('work', {}), digest('work', {'a': None}))
        self.assertEqual(digest('config', {'roles': ['R', 'C']}), digest('config', {'roles': ['C', 'R']}))
        self.assertNotEqual(digest('work', {'via': ['C1', 'C2']}), digest('work', {'via': ['C2', 'C1']}))
        self.assertNotEqual(digest('work', {}), digest('policy', {}))


if __name__ == '__main__': unittest.main()
