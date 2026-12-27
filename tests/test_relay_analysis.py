import unittest
from fdna.relay_analysis import resolve, unique


class TestPlanningCurves(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(id="one", feeder="a", receiver="b", device="u", start_ms=10, end_ms=20),
            dict(id="two", feeder="b", receiver="c", device="u", start_ms=20, end_ms=30),
            dict(id="local", feeder="c", receiver="d", device=None, start_ms=35, end_ms=35),
        ]

    def test_baseline_and_boundary(self):
        self.assertEqual(list(resolve(self.rows, None).values()), [1, 1, 1])
        curves = {"u": [[10, 20, 0], [20, 30, 0.371]]}
        self.assertEqual(list(resolve(self.rows, curves).values()), [0, 0.371, 1])

    def test_invalid_plans(self):
        for spans in ([], [[10, 30, True]], [[10, 30, 1.1]], [[10, 30, -1]],
                      [[10, 19, 1], [19, 30, 0]], [[10, 24, 0], [20, 30, 1]],
                      [[10, 30, 1], [40, 50, 1]], [[10, 29, 1]], [[10, 30, float("nan")]]):
            with self.subTest(spans=spans), self.assertRaises(ValueError):
                resolve(self.rows, {"u": spans})
        for bad in ({}, {"other": [[0, 40, 1]]}):
            with self.assertRaises(ValueError):
                resolve(self.rows, bad)
        with self.assertRaises(ValueError):
            unique([("u", []), ("u", [])])
