"""Generated orchestration settings do not override native task budgets."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from fdna.workflow_common import dumps
from workflow_tools import prepare_equipment_end_to_end as module


class PreparationTests(unittest.TestCase):
    def test_foreign_candidate_cap_is_not_inherited_or_written_to_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);case=root/'case';(case/'knowledge').mkdir(parents=True)
            for p in (root/'arcane_ontology.ttl',case/'arcane_ontology.ttl',case/'knowledge/facts.json',case/'knowledge/ontology.ttl'):
                p.write_text('{}')
            payload=dict(operation='chains',data=dict(physical_input=dict(
                knowledge=dict(ontology_files=['ontology.ttl'],fact_mappings_file='facts.json'),tasks=[dict(id='job-X')]),
                config=dict(budgets=dict(chains_per_task=17))))
            source=root/'source.json';source.write_text(dumps(payload),encoding='utf-8');original=source.read_bytes()
            baseline=root/'baseline.json';baseline.write_text(dumps(dict(tasks=['X'],candidate_cap=999,rules='rules.json')),encoding='utf-8')
            (root/'rules.json').write_text(dumps(dict(scope=dict(tasks=['job-X']))),encoding='utf-8')
            output=root/'generated/new'
            def export(p,destination):
                self.assertEqual(p['data']['config']['budgets']['chains_per_task'],17)
                destination.mkdir(parents=True)
                return {},dict(status='passed'),dict(status='passed',tasks=['X'])
            with patch.object(module,'ROOT',root),patch.object(module,'prepare_native',side_effect=export):
                module.prepare(source,case,baseline,output,str(root/'run'),'test','approved synthetic fixture')
            config=module.read(output/'controller.json')
            self.assertNotIn('candidate_cap',config)
            self.assertEqual(source.read_bytes(),original)
