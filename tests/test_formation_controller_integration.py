"""New temporary synthetic fits -> publication -> actual sweep consumer.

Does not generate native candidates, run OWL, or use historical experiment files.
"""
from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fdna.formation_source import parse,file_hash
from fdna.formation_publication import verify
from fdna.formation_fit_inputs import prepare
from fdna.formation_simulation import configuration,run
from fdna.formation_acceptance import audit_sweep
from fdna.network_workflow import fit_network,analyze_dependencies,export_outputs
from fdna.workflow_common import make_model,write_bundle,dumps
from fdna.formation_dependency_sweep import main as scan_main
from workflow_tools.run_formation_fdna_fits import audit_and_summarize,archive_native,fitted_exports,finalize_publication
from workflow_tools.render_formation_dependency_examples import main as render_main
from workflow_tools.run_formation_analysis import final_report
from tests.test_formation_simulation import fixture


class DownstreamIntegrationTests(unittest.TestCase):
    def test_two_models_publish_and_real_scan_accepts_without_manual_manifest(self):
        network,side=fixture()
        network['nodes']=network['nodes'][:3];network['edges']=network['edges'][:2]
        side['outputs']=side['outputs'][:3];side['shared_partners']=[]
        # Non-numeric task identity: no T1 or 15-task dependency is permitted.
        for n in side['outputs']:
            n['task_id']='mission-Alpha';n['artifact_id']=n['id']
            n['shared_capability_candidate_id']='synthetic-'+n['id']
        side.update(format_version='synthetic-test-only',source_projection_content_sha256='synthetic',
            review_content_sha256='synthetic',dependency_reviews=[],review_gate={'status':'approved_assumption','scope':'synthetic-test-only'})
        generated=run(network,side,configuration(network,side,repetitions=1))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);structure=root/'structure';samples=root/'samples';fit=root/'fit_revision/payload';configs=root/'configs'
            write_bundle(structure,{'network.json':dumps(network),'sidecar.json':dumps(side)})
            write_bundle(samples,{'samples.json':dumps(generated['rows'])})
            protocol=prepare(structure,samples/'samples.json',configs,starts=2,max_nfev=1000)
            metrics=[]
            fast_fit=root/'fast_fit'
            for mode in protocol['order']:
                config=parse((configs/(mode+'_config.json')).read_bytes())
                report=fit_network(network,generated['rows'],config)
                self.assertEqual(report['status'],'complete')
                audit=audit_and_summarize(report,generated['rows'])
                metrics.extend(audit['metrics'])
                outputs=export_outputs(report,analyze_dependencies(report,generated['rows'],config['analysis']))
                outputs.update(fitted_exports(report,make_model(network),generated['baseline'],side))
                outputs['review.json']=dumps(dict(native_computation_status=report['status'],independent_prediction_audit=audit))
                outputs['input_binding.json']=dumps(dict(samples_sha256=file_hash(samples/'samples.json'),
                    network_sha256=file_hash(structure/'network.json'),sidecar_sha256=file_hash(structure/'sidecar.json')))
                write_bundle(fit/mode,outputs);archive_native(fit/mode)
                fast_audit=audit_and_summarize(report,generated['rows'],production_fast=True)
                self.assertEqual(fast_audit['metrics'],audit['metrics'])
                outputs['review.json']=dumps(dict(native_computation_status=report['status'],independent_prediction_audit=fast_audit))
                write_bundle(fast_fit/mode,outputs)
                with patch('workflow_tools.run_formation_fdna_fits.inspect_archive',side_effect=AssertionError('ZIP replay')):
                    archive_native(fast_fit/mode,production_fast=True)
            (fit/'comparison.json').write_text(dumps(dict(metrics=metrics,input_bindings=[dict(model=m) for m in protocol['order']])),encoding='utf-8')
            finalize_publication(fit,protocol)
            verify(fit,['comparison.json'])
            shutil.copyfile(fit/'comparison.json',fast_fit/'comparison.json')
            with self.assertRaises(ValueError):
                finalize_publication(fast_fit,protocol)
            with patch('workflow_tools.run_formation_fdna_fits.inspect_archive',side_effect=AssertionError('ZIP replay')):
                finalize_publication(fast_fit,protocol,production_fast=True)
            # A separate test consumer can still inspect the actual fast exports.
            verify(fast_fit,['comparison.json'])
            # The interactive initialization consumer must work before any
            # sweep exists, using only the accepted fit, structure and samples.
            from workflow_tools.formation_interactive_stage import prepare as prepare_point
            selected=side['outputs'][0]
            q=dict(task=selected['task_id'],model='free_delta',group=generated['rows'][0]['fit_group'],
                role=selected['role'],se=37.5,basis='synthetic single-point integration')
            point=prepare_point(fit,structure,samples/'samples.json',q,'synthetic-point',root/'point')
            self.assertEqual(point['se'],37.5)
            self.assertFalse(parse((root/'point/protocol.json').read_bytes())['full_scan_executed'])
            self.assertFalse((root/'scan').exists())
            argv=['scan','--fit',str(fit),'--structure',str(structure),'--samples',str(samples/'samples.json'),'--output',str(root/'scan')]
            with patch('sys.argv',argv),redirect_stdout(io.StringIO()):self.assertEqual(scan_main(),0)
            audit=audit_sweep(root/'scan',network,side)
            fast_args=[str(fast_fit) if s==str(fit) else str(root/'fast_scan') if s==str(root/'scan') else s for s in argv]
            with patch('sys.argv',fast_args+['--production-fast']),redirect_stdout(io.StringIO()):
                self.assertEqual(scan_main(),0)
            self.assertEqual((root/'scan/curves.json').read_bytes(),(root/'fast_scan/curves.json').read_bytes())
            counts=parse((root/'fast_scan/verification.json').read_bytes())
            self.assertEqual(counts['negative_points'],audit['negative_points'])
            self.assertEqual(counts['negative_points_inside_marked_support'],audit['negative_points_inside_marked_support'])
            self.assertEqual(audit['points_checked'],2*3*3*101)
            scan_revision=root/'scan_revision';scan_revision.mkdir()
            (scan_revision/'sweep_audit.json').write_text(dumps(audit),encoding='utf-8')
            revision=root/'report_revision';revision.mkdir();shutil.copytree(root/'scan',revision/'payload')
            argv=['render','--directory',str(revision/'payload'),'--structure',str(structure)]
            with patch('sys.argv',argv),redirect_stdout(io.StringIO()):self.assertEqual(render_main(),0)
            self.assertEqual(parse((revision/'payload/example_figure_manifest.json').read_bytes())['example_task'],'mission-Alpha')
            from workflow_tools.formation_timing import summarize_stages
            runtime=SimpleNamespace(root=root,commit={'run_id':'synthetic-test-only'},used={'fit_and_publish':{'revision':'fit_revision'}},
                timing_summary=lambda:summarize_stages([],elapsed_seconds=0))
            required,_=final_report(revision,{'experiment_id':'synthetic-test-only'},runtime,scan_revision,structure,'synthetic.log')
            report=(revision/'payload/能力依赖分析报告.md').read_text(encoding='utf-8')
            self.assertIn('留出RMSE',report);self.assertIn('R0',report);self.assertIn(str(audit['points_checked']),report)
            self.assertIn('payload/stage_evidence.json',required)
            curves=parse((root/'scan/curves.json').read_bytes())
            curves['series'][0]['grid_y'][17]+=.1
            (root/'scan/curves.json').write_text(dumps(curves),encoding='utf-8')
            with self.assertRaises(ValueError):audit_sweep(root/'scan',network,side)
            # Missing a required environment can never receive a new publication.
            (fit/'publication_manifest.json').unlink()
            (fit/'base/fitted_models/normal.json').unlink()
            with self.assertRaises((ValueError,OSError)):finalize_publication(fit,protocol)
            self.assertFalse((fit/'publication_manifest.json').exists())


if __name__=='__main__':unittest.main()
