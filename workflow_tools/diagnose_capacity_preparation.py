"""Isolated capacity phase-A observations; never changes production algorithms.

Detailed observation is a separate run, not a performance baseline. Instrumented
ASTs retain original statements/tests and observe iterator visits once. No
candidate, policy, task name, passed flag or optimization is supplied by this tool.
"""
import argparse
import ast
from collections import Counter, defaultdict
from contextlib import contextmanager, ExitStack
from datetime import datetime, timezone
from functools import wraps
import gzip
import inspect
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import textwrap
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workflow_tools.benchmark_formation_native import digest, semantic_projection, peak_memory


class Observer:
    def __init__(self):
        self.side = 'setup'
        self.flow = None
        self.batch = None
        self.attempt = None
        self.events, self.stack, self.attempts, self.batches = [], [], [], []
        self.objects = {}
        self.last_generation = None

    @contextmanager
    def context(self, **values):
        old = {k: getattr(self, k) for k in values}
        for k, v in values.items():
            setattr(self, k, v)
        try:
            yield
        finally:
            for k, v in old.items():
                setattr(self, k, v)

    @contextmanager
    def span(self, label):
        row = dict(call=len(self.events) + 1, parent=self.stack[-1]['call'] if self.stack else None,
                   label=label, side=self.side, flow=self.flow, batch=self.batch,
                   attempt=self.attempt, counters={}, sizes={}, status='running')
        self.events.append(row)
        self.stack.append(row)
        start = perf_counter()
        try:
            yield row
            row['status'] = 'returned'
        except BaseException as exc:
            row.update(status='raised', error_type=type(exc).__name__, error=str(exc))
            raise
        finally:
            row['seconds'] = perf_counter() - start
            assert self.stack.pop() is row

    def count(self, key, amount=1):
        row = self.stack[-1]
        row['counters'][key] = row['counters'].get(key, 0) + amount

    @contextmanager
    def block(self, label):
        row = self.stack[-1]
        stat = row.setdefault('blocks', {}).setdefault(label, dict(calls=0, seconds=0.))
        start = perf_counter()
        try:
            yield
        finally:
            stat['calls'] += 1
            stat['seconds'] += perf_counter() - start

    def capture(self, label, value):
        self.stack[-1]['sizes'][label] = len(value)

    def scan(self, values, label):
        # No len(table)*calls estimate and no second pass over an iterator.
        for value in values:
            self.count(label)
            yield value

    def predicate(self, value, label, invert=False):
        self.count(label + '.tested')
        if bool(value) != invert:
            self.count(label + '.matched')
        return value

    def wrap(self, fn, label):
        @wraps(fn)
        def invoke(*args, **kwargs):
            with self.span(label) as row:
                result = fn(*args, **kwargs)
            # Scalar dimensions only; no candidate/input containers are retained.
            if label.endswith('work_records') or label.endswith('reconstruct_works'):
                row['sizes'] = dict(works=len(result), participants=sum(len(w['participants']) for w in result))
            elif label == 'subset':
                row['sizes'] = dict(resource_table=len(args[0]['policies']['multi_role_capacity']['resources']),
                                    rule_table=len(args[0]['policies']['multi_role_capacity']['rules']),
                                    resources=len(result[0]), rules=len(result[1]), works=len(args[1]))
            elif label in ('production.derive_demands', 'reference.reconstruct'):
                row['sizes'] = dict(resources=len(args[0]), works=len(args[1]), rules=len(args[2]), demands=len(result))
            elif label == 'canonical_bytes':
                row['sizes'] = dict(encoded_bytes=len(result))
            return result
        return invoke

    def install(self, stack):
        from task_flow import capacity_execution as bridge, capacity_execution_reference as facts
        from task_flow import capacity_ledger as ledger, capacity_reference as reference, capacity_canonical as canonical
        from task_flow import team_execution as execution, team_feasibility as native

        def replace(module, name, label, ast_observation=True):
            original = getattr(module, name)
            target = instrument(original, label, self) if ast_observation else original
            wrapped = self.wrap(target, label)
            stack.enter_context(patch.object(module, name, wrapped))
            return wrapped

        replace(canonical, 'canonical_bytes', 'canonical_bytes', False)
        prepared = replace(ledger, 'prepare', 'prepare')
        for module in (bridge, reference):
            stack.enter_context(patch.object(module, 'prepare', prepared))
        validated = replace(ledger, 'validate_demands', 'validate_demands')
        stack.enter_context(patch.object(reference, 'validate_demands', validated))
        derived = replace(ledger, 'derive_demands', 'production.derive_demands')
        stack.enter_context(patch.object(bridge, 'derive_demands', derived))
        evaluated = replace(ledger, 'evaluate', 'production.evaluate', False)
        stack.enter_context(patch.object(bridge, 'evaluate', evaluated))
        replace(reference, 'reconstruct', 'reference.reconstruct')
        replace(reference, 'reference_evaluate', 'reference.evaluate', False)
        replace(bridge, 'work_records', 'production.work_records')
        replace(facts, 'reconstruct_works', 'reference.reconstruct_works')
        replace(bridge, '_subset', 'subset')
        replace(bridge, '_attachment', 'attachment')
        replace(bridge, '_attach', 'production.attach', False)
        replace(bridge, '_reference_attachment', 'reference.attach', False)

        original_init = bridge.CapacityBatch.__init__
        def initialize(obj, scene):
            token = 'batch-' + str(len(self.batches) + 1)
            row = dict(batch=token, side=self.side, flow=self.flow, status='preparing')
            self.batches.append(row)
            self.objects[obj] = token  # Local handle only, never cross-side identity.
            try:
                with self.context(batch=token), self.span('fixed_batch_preparation'):
                    original_init(obj, scene)
            except BaseException as exc:
                row.update(status='raised', error_type=type(exc).__name__, error=str(exc))
                raise
            model = scene['policies']['multi_role_capacity']
            fixed = dict(model=model, aliases=[dict(alias=a['id'], uid=a['attributes']['physical_id'])
                                               for a in scene['artifacts']])
            # Diagnostic metadata outside the measured constructor. No public
            # evidence() call, which would perform additional canonicalization.
            row.update(status='prepared', snapshot_sha256=digest(fixed), resources=len(model['resources']),
                       rules=len(model['rules']), aliases=len(fixed['aliases']),
                       versions=[bridge.MODEL, bridge.POLICY, canonical.VERSION])
        stack.enter_context(patch.object(bridge.CapacityBatch, '__init__', initialize))

        original_flow = native.generate_chains
        def flow(task, flow_id, *args, **kwargs):
            with self.context(flow=flow_id):
                return original_flow(task, flow_id, *args, **kwargs)
        stack.enter_context(patch.object(native, 'generate_chains', flow))

        original_materialize = execution.materialize
        original_verify = execution.verify_execution
        def attempt(fn, args, kwargs, reference_side):
            prepared = kwargs.get('prepared')
            batch = self.objects.get(prepared.capacity) if prepared is not None else None
            chain = args[0] if reference_side else None
            flow_id = chain['flow_id'] if reference_side else self.flow
            row = dict(attempt='attempt-' + str(len(self.attempts) + 1), side=self.side,
                       flow=flow_id, batch=batch, candidate_id=chain['candidate_id'] if chain else None,
                       status='running', coverage='reached_verify_execution' if chain else 'reached_materialize')
            self.attempts.append(row)
            if batch:
                br = next(b for b in self.batches if b['batch'] == batch)
                if br['flow'] is not None and br['flow'] != flow_id:
                    raise ValueError('diagnostic batch associated with different flows')
                br['flow'] = flow_id
            try:
                with self.context(attempt=row['attempt'], batch=batch, flow=flow_id):
                    result = fn(*args, **kwargs)
                row['status'] = 'returned'
            except BaseException as exc:
                row.update(status='raised', error_type=type(exc).__name__, error=str(exc))
                raise
            if not reference_side:
                attachment = result[0].get('capacity_ledger')
                row['scope_id'] = attachment['works'][0]['scope_id'] if attachment and attachment['works'] else None
                self.last_generation = row
            return result
        stack.enter_context(patch.object(execution, 'materialize',
            lambda *a, **k: attempt(original_materialize, a, k, False)))
        stack.enter_context(patch.object(execution, 'verify_execution',
            lambda *a, **k: attempt(original_verify, a, k, True)))

        original_identity = native.identity
        def identity(*args, **kwargs):
            cid = original_identity(*args, **kwargs)
            ex = args[4] if len(args) > 4 else kwargs.get('execution')
            if ex and self.last_generation:
                works = ex.get('capacity_ledger', {}).get('works', [])
                scope = works[0]['scope_id'] if works else None
                row = self.last_generation
                if row['flow'] != args[1] or row.get('scope_id') != scope or row['candidate_id'] is not None:
                    raise ValueError('diagnostic candidate association is ambiguous')
                row['candidate_id'] = cid
            return cid
        stack.enter_context(patch.object(native, 'identity', identity))

    def summary(self):
        totals = {}
        for e in self.events:
            key = e['side'] + '/' + e['label']
            row = totals.setdefault(key, dict(calls=0, seconds=0., counters=Counter(), sizes={}, blocks={}))
            row['calls'] += 1
            row['seconds'] += e['seconds']
            row['counters'].update(e['counters'])
            for name, stat in e.get('blocks', {}).items():
                target = row['blocks'].setdefault(name, dict(calls=0, seconds=0.))
                target['calls'] += stat['calls']
                target['seconds'] += stat['seconds']
            for k, v in e['sizes'].items():
                stat = row['sizes'].setdefault(k, dict(total=0, minimum=v, maximum=v, observations=0))
                stat.update(total=stat['total'] + v, minimum=min(stat['minimum'], v),
                            maximum=max(stat['maximum'], v), observations=stat['observations'] + 1)
        return totals

    def check_correspondence(self, candidate_ids):
        for b in self.batches:
            matches = [x for x in self.batches if x['side'] != b['side'] and x['flow'] == b['flow']]
            if len(matches) != 1 or any(matches[0].get(k) != b.get(k) for k in ('snapshot_sha256', 'versions')):
                raise ValueError('input/snapshot identity mismatch between generation and reference')
        generated = Counter(a['candidate_id'] for a in self.attempts if a['side'] == 'generation' and a['candidate_id'])
        referenced = Counter(a['candidate_id'] for a in self.attempts if a['side'] == 'reference' and a['candidate_id'])
        if generated != referenced or set(generated) != set(candidate_ids):
            raise ValueError('diagnostic candidate correspondence incomplete')

    def write(self, output, input_hash=None):
        for b in self.batches:
            b['source_input_hash'] = input_hash
        for a in self.attempts:
            a['pairing_status'] = ('has_natural_candidate_id' if a['candidate_id'] else
                                   'raised_before_candidate_id' if a['status'] == 'raised' else
                                   'not_emitted_after_materialization; precise later rejection not observed')
        for name, rows in [('calls', self.events), ('attempts', self.attempts), ('batches', self.batches)]:
            with (output / (name + '.jsonl')).open('w', encoding='utf-8') as stream:
                for row in rows:
                    stream.write(json.dumps(row, ensure_ascii=False) + '\n')
        (output / 'observations.json').write_text(json.dumps(self.summary(), indent=2), encoding='utf-8')


def instrument(fn, label, observer):
    """Add observations to original AST; no selection/validation is reimplemented."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef))
    function.decorator_list = []
    def call(name, *args):
        return ast.Call(ast.Name('_capacity_diagnostic_' + name, ast.Load()), list(args), [])
    def span(stmt, name):
        return ast.copy_location(ast.With([ast.withitem(call('span', ast.Constant(name)))], [stmt]), stmt)

    class Visit(ast.NodeTransformer):
        def visit_comprehension(self, node):
            text = ast.unparse(node.iter)
            node = self.generic_visit(node)
            tag = ('resource_full_rows' if label == 'subset' and text == "config['resources']" else
                   'rule_full_rows' if label == 'subset' and text == "config['rules']" else
                   'resource_subset_rows' if label == 'subset' and text == 'resources' else
                   'artifact_map_rows' if 'artifacts' in text else None)
            if tag:
                node.iter = call('scan', node.iter, ast.Constant(tag))
                if label == 'subset' and node.ifs:
                    node.ifs = [call('predicate', v, ast.Constant(tag + '.selected'), ast.Constant(False)) for v in node.ifs]
            return node

        def visit_For(self, node):
            text = ast.unparse(node.iter)
            node = self.generic_visit(node)
            if label in ('production.derive_demands', 'reference.reconstruct') and text in ('rules', 'works', 'expected_works'):
                node.iter = call('scan', node.iter, ast.Constant(text + '_visits'))
            if label in ('production.derive_demands', 'reference.reconstruct') and text == 'rules':
                split = next(i for i, stmt in enumerate(node.body) if isinstance(stmt, (ast.For, ast.If)))
                prefix = node.body[:split]
                node.body = [ast.With([ast.withitem(call('block', ast.Constant('fixed_rule_checks')))], prefix)] + node.body[split:]
            if label == 'prepare' and text in ('resources', 'works'):
                node.iter = call('scan', node.iter, ast.Constant(text + '_validation_rows'))
                return span(node, 'prepare.fixed_resources' if text == 'resources' else 'prepare.dynamic_works')
            return node

        def visit_If(self, node):
            text = ast.unparse(node.test)
            node = self.generic_visit(node)
            if label in ('production.derive_demands', 'reference.reconstruct') and "p['uid']" in text and "p['role']" in text:
                node.test = call('predicate', node.test, ast.Constant('applicability'), ast.Constant(True))
            return node

        def visit_Assign(self, node):
            node = self.generic_visit(node)
            names = [n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
            tag = ('alias_map' if 'artifacts' in names else 'owners' if label == 'subset' and 'owners' in names else
                   'resource_selection' if label == 'subset' and 'resources' in names else
                   'scope_identity' if 'scope' in names else None)
            if not tag:
                return node
            wrapped = span(node, label + '.' + tag)
            if tag == 'owners':
                wrapped.body.append(ast.Expr(call('capture', ast.Constant('owners'), ast.Name('owners', ast.Load()))))
            return wrapped

        def visit_Return(self, node):
            node = self.generic_visit(node)
            return span(node, 'subset.rule_selection') if label == 'subset' else node

    tree = ast.fix_missing_locations(Visit().visit(tree))
    namespace = dict(fn.__globals__, _capacity_diagnostic_span=observer.span,
                     _capacity_diagnostic_scan=observer.scan, _capacity_diagnostic_predicate=observer.predicate,
                     _capacity_diagnostic_block=observer.block, _capacity_diagnostic_capture=observer.capture)
    exec(compile(tree, '<capacity-phase-A:' + label + '>', 'exec'), namespace)
    return namespace[function.name]


def bindings(inputs):
    from workflow_tools.run_formation_analysis import environment
    from fdna.formation_source import file_hash
    files = list(inputs.rglob('*.json'))
    for folder in ('task_flow', 'design', 'adapters'):
        files += list((ROOT / folder).glob('*.py')) + list((ROOT / folder).glob('*.json'))
    files += list((ROOT / 'knowledge').rglob('*.ttl')) + list(ROOT.glob('*.ttl'))
    files += [Path(__file__), ROOT / 'workflow_tools/benchmark_formation_native.py']
    return dict(files={str(p.resolve()): file_hash(p) for p in sorted(set(files))}, environment=environment(),
                environment_variables={k: os.environ.get(k) for k in
                    ('PYTHONHASHSEED', 'JAVA_HOME', 'JAVA_TOOL_OPTIONS', '_JAVA_OPTIONS',
                     'OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS')})


def worker(inputs, output, observed):
    from task_flow.contracts import read_json
    from task_flow import team_feasibility as native, team_verify as verifier
    from workflow_tools.formation_timing import Timings
    before = bindings(inputs)
    observer = Observer()
    timing = Timings()
    report = None
    try:
        manifest = read_json(inputs / 'jobs.json')
        jobs = [dict(task_id=j['task_id'], catalog=read_json(inputs / j['catalog_file']),
                     request=read_json(inputs / j['request_file'])) for j in manifest['jobs']]
        scene, mapping, config = [read_json(inputs / (n + '.json'), allow_finite_floats=True)
                                  for n in ('scene', 'mapping', 'config')]
        with ExitStack() as stack, timing.activate():
            if observed:
                observer.install(stack)
            with observer.context(side='generation'):
                start = perf_counter()
                report = native.run_teams(jobs, scene, mapping, config)
                generation = perf_counter() - start
            expected_input = report['input_hash']
            with observer.context(side='reference'):
                start = perf_counter()
                check = verifier.verify_teams(report, expected_input_hash=expected_input)
                verification = perf_counter() - start
        if check['status'] != 'passed':
            raise ValueError('fresh independent verification failed: ' + str(check))
        if observed:
            observer.check_correspondence(report['candidates'])
        if before != bindings(inputs):
            raise ValueError('input/source/environment binding changed during attempt')
        result = dict(status='passed', observed=observed, bindings=before, input_hash=expected_input,
                      candidates=len(report['candidates']), verification=check,
                      semantic_sha256=digest(semantic_projection(report)),
                      candidate_order_sha256=digest(list(report['candidates'])),
                      candidates_sha256=digest(report['candidates']), budget=report['budget'],
                      generation_seconds=generation, verification_seconds=verification,
                      combined_seconds=generation + verification, timing=timing.report(), peak_memory=peak_memory(),
                      interpretation='observed run includes diagnostic overhead; inclusive nested times cannot be summed' if observed else
                      'uninstrumented production path with existing timers; excludes input loading, serialization and publication')
        with gzip.open(output / 'report.json.gz', 'wt', encoding='utf-8') as stream:
            json.dump(report, stream, ensure_ascii=False)
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(dict(observed=observed, candidates=len(report['candidates']),
                             generation=generation, verification=verification)), flush=True)
    except BaseException as exc:
        (output / 'failure.json').write_text(json.dumps(dict(error_type=type(exc).__name__, error=str(exc)),
                                                        ensure_ascii=False), encoding='utf-8')
        raise
    finally:
        if observed:
            observer.write(output, report.get('input_hash') if report else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--baseline-repetitions', type=int, default=5)
    parser.add_argument('--worker', action='store_true')
    parser.add_argument('--observed', action='store_true')
    args = parser.parse_args()
    inputs, output = args.inputs.resolve(), args.output.resolve()
    if args.worker:
        return worker(inputs, output, args.observed)
    if args.baseline_repetitions < 1 or output.exists() or output.is_relative_to(inputs) or inputs.is_relative_to(output):
        raise ValueError('positive repetitions and new output separate from inputs required')
    output.mkdir(parents=True)
    attempts, rows = [], []
    initial = bindings(inputs)
    def save():
        (output / 'attempts.json').write_text(json.dumps(attempts, indent=2), encoding='utf-8')
    for index in range(args.baseline_repetitions + 1):
        observed = index == args.baseline_repetitions
        dest = output / ('observed' if observed else 'baseline-' + str(index + 1))
        dest.mkdir()
        row = dict(directory=dest.name, observed=observed, state='starting',
                   started_utc=datetime.now(timezone.utc).isoformat())
        attempts.append(row)
        save()
        if bindings(inputs) != initial:
            row['state'] = 'prelaunch_binding_mismatch'; save()
            raise ValueError(row['state'])
        command = [sys.executable, '-B', str(Path(__file__).resolve()), '--worker', '--inputs', str(inputs), '--output', str(dest)]
        if observed:
            command.append('--observed')
        start = perf_counter()
        try:
            with (dest / 'stdout.log').open('w', encoding='utf-8') as out, (dest / 'stderr.log').open('w', encoding='utf-8') as err:
                code = subprocess.call(command, cwd=ROOT, stdout=out, stderr=err)
        except BaseException as exc:
            row.update(state='launch_or_supervision_failed', error_type=type(exc).__name__, error=str(exc),
                       finished_utc=datetime.now(timezone.utc).isoformat())
            save()
            raise
        row.update(exit_code=code, invocation_seconds=perf_counter()-start,
                   state='returned' if code == 0 else 'failed', finished_utc=datetime.now(timezone.utc).isoformat())
        save()
        if code:
            raise RuntimeError('diagnostic attempt failed; see ' + str(dest))
        result = json.loads((dest / 'result.json').read_text(encoding='utf-8'))
        if bindings(inputs) != initial or result['bindings'] != initial:
            row['state'] = 'postlaunch_binding_mismatch'; save()
            raise ValueError(row['state'])
        if rows:
            for key in ('input_hash', 'semantic_sha256', 'candidate_order_sha256', 'candidates_sha256', 'budget', 'verification'):
                if result[key] != rows[0][key]:
                    row.update(state='equivalence_failed', field=key); save()
                    raise ValueError('observation changed output: ' + key)
        rows.append(result)
        print(dest.name, result['combined_seconds'], 'seconds; passed', flush=True)
    baseline = rows[:-1]
    summary = dict(status='passed', scope='phase A only; no optimized implementation or formal full run',
                   attempts=attempts, equivalent_observation=True, candidates=rows[0]['candidates'],
                   input_hash=rows[0]['input_hash'], semantic_sha256=rows[0]['semantic_sha256'],
                   baseline={k: dict(median=statistics.median(r[k] for r in baseline),
                                     minimum=min(r[k] for r in baseline), maximum=max(r[k] for r in baseline))
                             for k in ('generation_seconds', 'verification_seconds', 'combined_seconds')})
    (output / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
