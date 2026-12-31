"""Read-only timing of repeated checks using a local, completed run."""
from pathlib import Path
from statistics import median
from time import perf_counter
import argparse
import contextlib
import io
import json
import sys
import zipfile
from unittest.mock import patch


def measure(name, action, count):
    times = []
    for _ in range(count):
        start = perf_counter()
        result = action()
        times.append(perf_counter()-start)
        if result.get('status') not in ('passed', 'skipped'):
            raise ValueError(name + ': unexpected audit status')
    print(json.dumps(dict(stage=name, status=result['status'], seconds=times,
                          median=median(times))), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    sys.path.insert(0, str(args.workspace.resolve()))
    from fdna.formation_acceptance import audit_samples, audit_sweep
    from fdna.formation_task_outputs import load_checked_projection
    from fdna.formation_publication import verify
    from workflow_tools.run_formation_fdna_fits import audit_and_summarize, parse
    from workflow_tools import run_formation_fdna_fits as fits

    def payload(stage):
        (directory,) = (args.run/'stages'/stage).glob('r*/payload')
        return directory

    def read(path):
        return parse(path.read_bytes())

    structure = payload('task_output_structure')
    network, side = read(structure/'network.json'), read(structure/'sidecar.json')
    se = payload('se_generation')
    config = read(se.parent/'config/simulation_config.json')
    generated = dict(rows=read(se/'samples.json'), base_cases=read(se/'base_cases.json'),
                     baseline=read(se/'baseline_se.json')['node_values'],report=read(se/'generation_report.json'))
    measure('sample_audit', lambda: audit_samples(network,side,config,generated), args.repeats)
    measure('sweep_audit', lambda: audit_sweep(payload('dependency_scan'),network,side), args.repeats)
    fit = payload('fit_and_publish')
    for mode in read(payload('fit_inputs')/'protocol.json')['order']:
        with zipfile.ZipFile(fit/mode/'evidence.zip') as evidence:
            report = parse(evidence.read('workflow_report.json'))
        results = []
        for iteration in range(args.repeats):
            for fast in ([False,True] if iteration%2==0 else [True,False]):
                start = perf_counter()
                audit = audit_and_summarize(report,generated['rows'],production_fast=fast)
                elapsed = perf_counter()-start
                if audit['status'] != ('skipped' if fast else 'passed'):
                    raise ValueError('policy mismatch')
                if not results:
                    reference = audit
                if audit['metrics']!=reference['metrics'] or audit['node_results']!=reference['node_results']:
                    raise ValueError('prediction metrics or diagnostics differ: '+mode)
                results.append((fast,elapsed))
        for fast in (False,True):
            samples = [v for key,v in results if key==fast]
            print(json.dumps(dict(stage=mode,production_fast=fast,seconds=samples,median=median(samples))),flush=True)
        original = fits.equivalent_parameters
        diagnostic_times = []
        def timed_diagnostic(entry):
            start = perf_counter()
            result = original(entry)
            diagnostic_times.append(perf_counter()-start)
            return result
        with patch.object(fits,'equivalent_parameters',timed_diagnostic):
            start = perf_counter()
            result = audit_and_summarize(report,generated['rows'],production_fast=True)
            duration = perf_counter()-start
        if result['node_results']!=reference['node_results']:
            raise ValueError('diagnostics changed during profiling')
        print(json.dumps(dict(stage=mode,fast_total=duration,diagnostic_calls=len(diagnostic_times),
                              diagnostic=sum(diagnostic_times))),flush=True)
        del report, reference
    def publication():
        verify(fit,['comparison.json'])
        return dict(status='passed')
    measure('fit_publication_integrity',publication,args.repeats)
    def source_recheck():
        with contextlib.redirect_stdout(io.StringIO()):
            facts = load_checked_projection(payload('capability_facts')/'projection.json',
                                            payload('source_package'), args.workspace.resolve(),
                                            verification_records=[], consumer='fit_and_publish')
        return facts['independent_verification']
    measure('source_consumer_projection',source_recheck,args.repeats)


if __name__=='__main__':
    main()
