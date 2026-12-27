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

class ArchiveTests(unittest.TestCase):
    def test_paths_and_publication(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from fdna.relay_analysis import confined, publish
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            run = root / "run"
            run.mkdir()
            out = root / "output.json"
            publish(out, {"x": 1})
            with self.assertRaises(FileExistsError):
                publish(out, {"x": 2})
            with self.assertRaises(ValueError):
                publish(root / "invalid.json", {"x": float("nan")})
            self.assertEqual(set(root.iterdir()), {run, out})
            self.assertIn('"x": 1', out.read_text())
            for path in ("../output.json", str(out)):
                with self.assertRaises(ValueError):
                    confined(run, path)

    def test_resolved_directory_escape(self):
        import os
        import subprocess
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from fdna.relay_analysis import confined
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            run = root / "run"
            run.mkdir()
            link = run / "linked"
            (root / "outside.json").write_text("{}")
            if os.name == "nt":
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(root)],
                               check=True, capture_output=True)
            else:
                link.symlink_to(root, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "escapes"):
                confined(run, "linked/outside.json")

    def test_failed_link_preserves_other_files(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from fdna.relay_analysis import publish
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / "previous.json"
            existing.write_bytes(b"keep")
            with patch("fdna.relay_analysis.os.link", side_effect=PermissionError("publication")):
                with self.assertRaises(PermissionError):
                    publish(root / "new.json", {"test": True})
            self.assertEqual(list(root.iterdir()), [existing])
            self.assertEqual(existing.read_bytes(), b"keep")

    def test_completed_order_and_digest(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from fdna import relay_analysis as relay
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "result.json"
            argv = ["relay", str(root / "run"), str(output), "--incremental"]
            for name in ["z", "a"]:
                plan = root / (name + ".json")
                plan.write_text(json.dumps({"curves": {name: []}}))
                argv.extend(["--plan", str(plan)])
            completed = []

            def compute(curves=None, incremental=False):
                if curves is not None:
                    completed.extend(curves)
                return {"generator": {"x": 1}, "fdna": {"x": 1}}

            with patch("sys.argv", argv), patch.object(relay, "extract", return_value={}), patch.object(relay, "Analysis") as session:
                session.return_value.run.side_effect = compute
                relay.main()
            record = relay.decode(output.read_bytes())
            self.assertEqual(record["plan_order"], completed)
            self.assertEqual(completed, ["z", "a"])
            expected = record["result_sha256"]
            self.assertEqual(relay.result_digest(record), expected)
            for field, value in [("format_version", "changed"), ("incremental", False),
                                 ("plan_order", ["a", "z"]), ("plans", {})]:
                self.assertNotEqual(relay.result_digest({**record, field: value}), expected)
