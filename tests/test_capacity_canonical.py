"""Fixed canonical bytes and SHA-256 vectors, not generated expected hashes."""
import hashlib
import unittest

from task_flow.capacity_canonical import canonical_bytes, digest, loads


class CapacityCanonicalTests(unittest.TestCase):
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
