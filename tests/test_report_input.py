"""Generated report limits remain separate from ordinary task inputs."""
import json
from pathlib import Path
import tempfile
import unittest
from task_flow.contracts import ContractError, read_json, read_report_json


class ReportInputTests(unittest.TestCase):
    def test_large_generated_report_roundtrip_keeps_ordinary_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'report.json'
            source={'format_version':'synthetic-report','rows':[0]*1000000}
            path.write_text(json.dumps(source),encoding='utf-8')
            with self.assertRaises(ContractError):read_json(path,allow_finite_floats=True)
            self.assertEqual(read_report_json(path),source)

    def test_report_budgets_and_json_checks_still_apply(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'report.json'
            path.write_text('{"rows":[1,2,3]}',encoding='utf-8')
            with self.assertRaises(ContractError):read_report_json(path,max_tree_nodes=4)
            with self.assertRaises(ContractError):read_report_json(path,max_bytes=4)
            for source in ['{"score":NaN}','{"score":1,"score":2}', '['*49+'0'+']'*49]:
                path.write_text(source,encoding='utf-8')
                with self.assertRaises(ContractError):read_report_json(path)


if __name__=='__main__':unittest.main()
