"""Frozen FDNA edge loss, local paths and budgeted joint supply degradation.

All finite responses are recomputed on the full DAG. Path responses are joint
edge-set exposure, never exclusive attribution to one route.
"""
from collections import defaultdict
from copy import deepcopy
from itertools import combinations
import math
import random
import statistics

from .additive import evaluate_additive
from .branch_explanation import explain_node
from .engine import evaluate
from .model import ModelError, validate_model, topology
from .structure import digest
from .workflow_common import number, text


def default_config(targets, sources):
    """Explicit editable policy, not automatic discovery of business targets."""
    return dict(targets=targets, weight_basis='explicit simulated task output weights',
                retained_fractions=[1., .75, .5, .25, 0.], primary_fraction=0.,
                baseline_policy='all_holdout', path_sources=sources,
                max_paths=1000, max_path_states=10000, combination_budget=2,
                combination_fraction=0., random_seed=20261204, random_repetitions=5,
                max_evaluations=20000, tolerance=1e-8, tie_tolerance=1e-10,
                branch_tolerance=1e-8, difference_step=1e-4)


def validate_config(config, model):
    if not isinstance(config, dict):
        raise ModelError('边分析配置须为对象')
    required = set(default_config({}, []))
    if set(config)-required-{'thresholds', 'baseline_count', 'route_analysis'} or required-set(config):
        raise ModelError('边分析配置字段缺失或未知')
    nodes = {n['id'] for n in model['nodes']}
    weights = config['targets']
    if not isinstance(weights, dict) or not weights or set(weights)-nodes:
        raise ModelError('须显式指定已登记评价目标及权重')
    for n, w in weights.items():
        number(w, n+'权重', 0)
    try:
        total = math.fsum(weights.values())
    except OverflowError as exc:
        raise ModelError('权重和溢出') from exc
    if not math.isfinite(total) or total <= 0:
        raise ModelError('权重和须为正有限值')
    text(config['weight_basis'], '权重依据')
    fractions = config['retained_fractions']
    if not isinstance(fractions, list) or not fractions:
        raise ModelError('保留比例须为非空数组')
    for r in fractions:
        number(r, '保留比例', 0, 1)
    if len(set(fractions)) != len(fractions) or 1 not in fractions:
        raise ModelError('保留比例须包含1且不重复')
    number(config['primary_fraction'], '主要排名比例', 0, 1)
    if config['primary_fraction'] not in fractions:
        raise ModelError('主要排名比例不在登记档位中')
    number(config['combination_fraction'], '组合保留比例', 0, 1)
    for k in ('max_paths', 'max_path_states', 'combination_budget', 'random_repetitions', 'max_evaluations'):
        if type(config[k]) is not int or config[k] < 1:
            raise ModelError(k+'须为正整数')
    if type(config['random_seed']) is not int or config['random_seed'] < 0:
        raise ModelError('随机种子须为非负整数')
    for k in ('tolerance', 'tie_tolerance', 'branch_tolerance', 'difference_step'):
        number(config[k], k, 0)
        if not config[k] > 0:
            raise ModelError(k+'须为正数')
    if config['difference_step'] >= 1:
        raise ModelError('差分步长须小于1个SE点')
    if config['baseline_policy'] not in ('all_holdout', 'first_holdout', 'evenly_spaced_holdout'):
        raise ModelError('未知基准策略')
    if config['baseline_policy'] == 'evenly_spaced_holdout':
        if type(config.get('baseline_count')) is not int or config['baseline_count'] < 2:
            raise ModelError('等距基准数须至少2')
    elif 'baseline_count' in config:
        raise ModelError('baseline_count只用于等距策略')
    sources = config['path_sources']
    if (not isinstance(sources, list) or not sources or any(not isinstance(s, str) for s in sources)
            or len(set(sources)) != len(sources) or set(sources)-nodes):
        raise ModelError('路径源须为不重复的已登记节点数组')
    if 'thresholds' in config:
        if not isinstance(config['thresholds'], dict) or set(config['thresholds']) != set(weights):
            raise ModelError('达标阈值须完整覆盖评价目标')
        for n, v in config['thresholds'].items():
            number(v, n+'阈值', 0, 100)
    if 'route_analysis' in config:
        from .route_criticality import settings as route_settings
        route_settings(model,config)
    return {n: weights[n]/total for n in sorted(weights)}


def pairs(model):
    return sorted((e['feeder'], e['receiver']) for e in model['edges'])


def reachable(model, start):
    adjacency = defaultdict(list)
    for a, b in pairs(model):
        adjacency[a].append(b)
    seen, todo = set(), [start]
    while todo:
        for n in adjacency[todo.pop()]:
            if n not in seen:
                seen.add(n)
                todo.append(n)
    return seen


def enumerate_paths(model, config):
    adjacency = defaultdict(list)
    for a, b in pairs(model):
        adjacency[a].append(b)
    # Specified sources plus every edge receiver cover intervention start points.
    starts = sorted(set(config['path_sources']) | {b for _, b in pairs(model)})
    stack = [[s] for s in reversed(starts)]
    result, visits = [], 0
    while stack:
        if visits >= config['max_path_states']:
            break
        path = stack.pop()
        visits += 1
        if len(path) > 1 and path[-1] in config['targets']:
            if len(result) == config['max_paths']:
                stack.append(path)
                break
            result.append(dict(id='path-'+digest(path)[:16], nodes=path,
                               edges=[list(e) for e in zip(path, path[1:])], target=path[-1], budget=len(path)-1))
        stack.extend(path+[n] for n in reversed(adjacency[path[-1]]))
    return dict(paths=result, search_complete=not stack, visited_states=visits,
                starts=starts, scope='explicit sources and edge receivers to explicit evaluation targets')


def _quantile(values, q):
    ordered = sorted(values)
    pos = (len(ordered)-1)*q
    lo = int(pos)
    return ordered[lo]+(ordered[min(lo+1, len(ordered)-1)]-ordered[lo])*(pos-lo)


def rank(rows, field, tolerance):
    result = sorted(rows, key=lambda r: (-r[field], str(r['id'])))
    anchor = None
    position = 0
    for index, row in enumerate(result):
        if anchor is None or abs(row[field]-anchor) > tolerance:
            position, anchor = index+1, row[field]
        row['rank'] = position
    return result


def _summary(values):
    return dict(mean_loss=statistics.fmean(values), worst_loss=max(values),
                p10=_quantile(values, .1), p50=_quantile(values, .5), p90=_quantile(values, .9))


class Session:
    def __init__(self, job, config, counter):
        self.job, self.config, self.counter = job, config, counter
        self.model = job['model']
        validate_model(self.model)
        self.weights = validate_config(config, self.model)
        if job.get('task_conditioning'):
            from .route_criticality import route_contexts
            scope,contexts=route_contexts(self.model,config,job.get('mapping'))
            if scope!='task_bound' or set().union(*(set(c['nodes']) for c in contexts))!={n['id'] for n in self.model['nodes']}:
                raise ModelError('分任务FDNA须完整覆盖任务节点')
            targets=[t for c in contexts for t in c['targets']]
            if len(targets)!=len(set(targets)):raise ModelError('同一评价能力跨任务重复时，须先明确任务效能汇总，不能自动平均')
            for c in contexts:
                roots=set(c['nodes'])-{b for a,b in c['edges']}
                if roots!=set(c['sources']):raise ModelError('任务边绑定不完整或含未登记任务来源')
            job['task_contexts']=contexts
        self.edges = pairs(self.model)
        self.cache = {}
        self.evidence = {}
        self.scenarios = sorted(job['scenarios'], key=lambda s: s['id'])
        if len({s['id'] for s in self.scenarios}) != len(self.scenarios):
            raise ModelError('同一模型基准编号重复')
        if config['baseline_policy'] == 'first_holdout':
            self.scenarios = self.scenarios[:1]
        elif config['baseline_policy'] == 'evenly_spaced_holdout':
            count = min(config['baseline_count'], len(self.scenarios))
            if count > 1:
                self.scenarios = [self.scenarios[i*(len(self.scenarios)-1)//(count-1)] for i in range(count)]

    def evaluate(self, scenario, changes=()):
        changes = tuple(sorted(tuple(c) for c in changes))
        key = scenario['id'], changes
        if key in self.cache:
            return self.cache[key]
        self.counter['evaluations'] += 1
        if self.counter['evaluations'] > self.config['max_evaluations']:
            raise ModelError('边分析重算预算超限；未返回或发布不完整排名，请显式调整预算')
        intervention = dict(basis='explicit receiver-specific product quality scenario',
                            edges=[dict(feeder=a, receiver=b, retained_fraction=r) for a, b, r in changes]) if changes else None
        from .task_conditioned import evaluate_job
        core=evaluate_job(self.job,scenario,changes)
        values = {n['id']: n['value'] for n in core['nodes']}
        reasons = []
        # Conservative common domain: all declared nodes are required and recorded.
        for n, value in values.items():
            if value is None:
                reasons.append(dict(node=n, code='unknown', blockers=next(v['blockers'] for v in core['nodes'] if v['id'] == n)))
            elif not math.isfinite(value) or not 0 <= value <= 100:
                reasons.append(dict(node=n, code='outside_se_range', value=value))
        for node in core['nodes']:
            for context,value in node.get('task_values',{}).items():
                if value is None or not math.isfinite(value) or not 0<=value<=100:reasons.append(dict(node=node['id'],task_context=context,code='task_state_unknown_or_outside_range',value=value))
        extrapolation, unchecked = [], []
        ranges = self.job.get('training_ranges', {})
        for node in core['nodes']:
            for term in node['terms']:
                bounds = ranges.get(node['id'], {}).get(term['feeder'])
                if bounds is None:
                    unchecked.append([term['feeder'], node['id']])
                elif term['operability'] is not None and not bounds[0]-self.config['tolerance'] <= term['operability'] <= bounds[1]+self.config['tolerance']:
                    extrapolation.append([term['feeder'], node['id']])
        J = None if any(values[n] is None for n in self.weights) else math.fsum(w*values[n]/100 for n, w in self.weights.items())
        attainment = None
        if 'thresholds' in self.config and J is not None:
            attainment = math.fsum(w for n, w in self.weights.items() if values[n] >= self.config['thresholds'][n])
        task_branches={c['context']['id']:{n['id']:explain_node(n,self.config['branch_tolerance']) for n in c['core']['nodes']} for c in core.get('task_cores',[])}
        branches={}
        for node in core['nodes']:
            own=[b[node['id']] for b in task_branches.values() if node['id'] in b]
            if len(own)>1:
                branches[node['id']]=dict(node=node['id'],status='task_conditioned_shared',value=node['value'],constraints=[],binding_candidates=sorted({v for b in own for v in b['binding_candidates']}),branch_type='task_specific',edge_slopes=[],incoming_suspended=all(b['incoming_suspended'] for b in own))
            else:branches[node['id']]=own[0] if own else explain_node(node,self.config['branch_tolerance'])
        result = dict(sample=scenario['id'], changes=[list(c) for c in changes], values=values, J=J,
                      valid=not reasons, reasons=reasons, extrapolation=extrapolation,
                      coverage_unchecked=unchecked, attainment=attainment,
                      branches=branches,**(dict(task_values={c['context']['id']:{n['id']:n['value'] for n in c['core']['nodes']} for c in core['task_cores']},task_branches=task_branches) if task_branches else {}))
        self.cache[key] = result
        return result

    def edge_branch(self,state,feeder,receiver,context_id=None):
        if not self.job.get('task_conditioning'):return state['branches'][receiver]
        contexts=[c for c in self.job['task_contexts'] if [feeder,receiver] in c['edges'] and (context_id is None or c['id']==context_id)]
        if len(contexts)==1:return state['task_branches'][contexts[0]['id']][receiver]
        candidates=sorted({b for c in contexts for b in state['task_branches'][c['id']][receiver]['binding_candidates']})
        return dict(binding_candidates=candidates,edge_slopes=[dict(feeder=feeder,slope=None)],status='multiple_task_contexts',branch_type='task_specific')

    def response(self, scenario, changes):
        before, after = self.evaluate(scenario), self.evaluate(scenario, changes)
        valid = before['valid'] and after['valid']
        loss = None if before['J'] is None or after['J'] is None else before['J']-after['J']
        if valid and loss < -self.config['tolerance']:
            raise ModelError('固定非负FDNA模型中边输入受损导致目标效能上升')
        return dict(sample=scenario['id'], changes=after['changes'], valid=valid,
                    J_base=before['J'], J_after=after['J'], loss=loss,
                    relative_loss=loss/before['J'] if loss is not None and before['J'] > self.config['tolerance'] else None,
                    per_target={n: dict(before=before['values'][n], after=after['values'][n],
                                        loss=None if before['values'][n] is None or after['values'][n] is None else before['values'][n]-after['values'][n]) for n in self.weights},
                    attainment_before=before['attainment'], attainment_after=after['attainment'],
                    baseline_reasons=before['reasons'], reasons=after['reasons'],
                    extrapolated=bool(before['extrapolation'] or after['extrapolation']),
                    coverage_checked=not (before['coverage_unchecked'] or after['coverage_unchecked']))

    def experiment(self, definitions):
        """Common complete-case baselines across every compared intervention."""
        records = []
        common, covered = [], []
        exclusions = []
        for scenario in self.scenarios:
            rows = [dict(id=d['id'], **self.response(scenario, d['changes'])) for d in definitions]
            records.extend(rows)
            if rows and all(r['valid'] for r in rows):
                common.append(scenario['id'])
                if all(r['coverage_checked'] and not r['extrapolated'] for r in rows):
                    covered.append(scenario['id'])
            else:
                exclusions.append(dict(sample=scenario['id'], invalid_cases=[r['id'] for r in rows if not r['valid']],
                                       reason='no_interventions' if not rows else 'common_domain_failure'))
        summaries = []
        for d in definitions:
            selected = [r for r in records if r['id'] == d['id'] and r['sample'] in common]
            inside = [r['loss'] for r in selected if r['sample'] in covered]
            if selected:
                summaries.append(dict(id=d['id'], count=len(selected), **_summary([r['loss'] for r in selected]),
                                      per_target_mean={n:statistics.fmean(r['per_target'][n]['loss'] for r in selected) for n in self.weights},
                                      covered_count=len(inside), covered_mean_loss=statistics.fmean(inside) if inside else None))
        return dict(status='rankable' if common else 'not_rankable', records=records, summaries=summaries,
                    common_baselines=common, covered_baselines=covered, exclusions=exclusions,
                    available_baselines=len(self.scenarios), domain='all declared nodes finite in [0,100]; no clipping')


def edge_id(a, b):
    return 'edge-'+digest([a, b])[:16]


def edge_rankings(session):
    config = session.config
    definitions = [dict(id=f'{edge_id(a,b)}@{r!r}', changes=[(a,b,r)])
                   for a,b in session.edges for r in config['retained_fractions']]
    experiment = session.experiment(definitions)
    rankings, covered_rankings, stability = [], [], []
    for fraction in config['retained_fractions']:
        own = []
        for a,b in session.edges:
            sid = f'{edge_id(a,b)}@{fraction!r}'
            row = next((s for s in experiment['summaries'] if s['id']==sid), None)
            if row:
                from .task_conditioned import affected_nodes
                own.append(dict(**row, feeder=a, receiver=b, fraction=fraction,
                                reachable_targets=sorted(set(session.weights) & affected_nodes(session.job,b,(a,b)))))
        own = rank(own, 'mean_loss', config['tie_tolerance'])
        rankings.extend(own)
        covered = [dict(r) for r in own if r['covered_mean_loss'] is not None]
        covered_rankings.extend(rank(covered, 'covered_mean_loss', config['tie_tolerance']))
        individual = []
        fraction_ids={d['id'] for d in definitions if d['changes'][0][2]==fraction}
        for sample in experiment['common_baselines']:
            individual.extend(dict(sample=sample, **r) for r in rank(
                [dict(id=r['id'], loss=r['loss']) for r in experiment['records'] if r['sample']==sample and r['id'] in fraction_ids],
                'loss', config['tie_tolerance']))
        for r in own:
            positions = [s['rank'] for s in individual if s['id']==r['id']]
            stability.append(dict(id=r['id'], fraction=fraction, min_rank=min(positions), max_rank=max(positions),
                                  top_rank_frequency=sum(p==1 for p in positions)/len(positions)))
    branches = []
    for scenario in session.scenarios:
        before = session.evaluate(scenario)
        for a,b in session.edges:
            for fraction in config['retained_fractions']:
                after = session.evaluate(scenario, [(a,b,fraction)])
                bs, cs = session.edge_branch(before,a,b), session.edge_branch(after,a,b)
                slopes = next((e for e in bs['edge_slopes'] if e['feeder']==a), {})
                branches.append(dict(sample=scenario['id'], feeder=a, receiver=b, fraction=fraction,
                                     before=bs, after=cs, local_input_slope=slopes,
                                     switched=bs['binding_candidates'] != cs['binding_candidates'],
                                     sod_joint='sod_mean' in bs['binding_candidates'], cod_binding='cod:'+a in bs['binding_candidates']))
    frequencies = []
    for a,b in session.edges:
        for fraction in config['retained_fractions']:
            selected = [r for r in branches if r['sample'] in experiment['common_baselines'] and
                        (r['feeder'],r['receiver'],r['fraction'])==(a,b,fraction)]
            frequencies.append(dict(feeder=a, receiver=b, fraction=fraction, count=len(selected),
                **{k:statistics.fmean(float(r[k]) for r in selected) if selected else None for k in ('switched','sod_joint','cod_binding')}))
    return dict(**experiment, rankings=rankings, covered_rankings=covered_rankings, stability=stability,
                branch_records=branches, binding_frequencies=frequencies,
                primary_fraction=config['primary_fraction'])


def path_analysis(session, search):
    config = session.config
    paths, local, joint = search['paths'], [], []
    instances=session.job.get('mapping',{}).get('sidecar',{}).get('capability_instances',{})
    for p in paths:
        p['source_instances']={n:deepcopy(instances[n]) for n in p['nodes'] if n in instances}
    for scenario in session.scenarios:
        base = session.evaluate(scenario)
        for p in paths:
            gain, ambiguity = 1., []
            for a,b in p['edges']:
                explanation = session.edge_branch(base,a,b,p.get('context_id'))
                slope = next((s for s in explanation['edge_slopes'] if s['feeder']==a), {})
                if slope.get('slope') is None:
                    ambiguity.append(b)
                else:
                    gain *= slope['slope']
            local.append(dict(id=p['id'], sample=scenario['id'], target=p['target'], budget=p['budget'],
                              valid=base['valid'] and not ambiguity, gain=gain if base['valid'] and not ambiguity else None,
                              ambiguous_nodes=ambiguity, unit='target SE per source-node SE',
                              derivative_location=p['nodes'][0], retained_fractions='intact baseline, r=1',
                              evidence='local_unique_branch' if base['valid'] and not ambiguity else 'not_differentiable_or_invalid'))
    for budget in sorted({p['budget'] for p in paths}):
        own = [p for p in paths if p['budget']==budget]
        experiment = session.experiment([dict(id=p['id'], changes=[(a,b,config['combination_fraction']) for a,b in p['edges']]) for p in own])
        lookup={p['id']:p for p in own}
        for row in experiment['records']:
            p=lookup[row['id']]
            scenario=next(s for s in session.scenarios if s['id']==row['sample'])
            before=session.evaluate(scenario)
            after=session.evaluate(scenario,row['changes'])
            changed=[n for n in p['nodes'] if before['values'][n] is not None and after['values'][n] is not None
                     and abs(before['values'][n]-after['values'][n])>config['tolerance']]
            row['path_evidence']=dict(responding_path_nodes=changed,
                target_responded=p['target'] in changed,
                branch_switch_nodes=[n for n in p['nodes'] if before['branches'][n]['binding_candidates']!=after['branches'][n]['binding_candidates']],
                interpretation='finite joint exposure response; no exclusive-route attribution')
        experiment['budget'] = budget
        experiment['rankings'] = rank(experiment['summaries'], 'mean_loss', config['tie_tolerance'])
        joint.append(experiment)
    # Local comparisons also use a common differentiable baseline set per budget.
    local_rankings = []
    for budget in sorted({p['budget'] for p in paths}):
        own = [p for p in paths if p['budget']==budget]
        common = [s['id'] for s in session.scenarios if all(r['valid'] for r in local if r['sample']==s['id'] and r['budget']==budget)]
        entries = []
        for p in own:
            gains = [r['gain'] for r in local if r['id']==p['id'] and r['sample'] in common]
            if gains:
                entries.append(dict(id=p['id'], budget=budget, mean_gain=statistics.fmean(gains), common_baselines=common))
        local_rankings.extend(rank(entries, 'mean_gain', config['tie_tolerance']))
    return dict(**search, local_records=local, local_rankings=local_rankings, joint_by_budget=joint,
                interpretation='joint edge-set exposure, not exclusive path contribution; ranking within equal edge count only')


def structural_metrics(model, targets):
    """Directed unweighted Brandes edge betweenness, separate from FDNA loss."""
    nodes = sorted(n['id'] for n in model['nodes'])
    adjacency = {n:[] for n in nodes}
    for a,b in pairs(model):
        adjacency[a].append(b)
    scores = dict.fromkeys(pairs(model), 0.)
    for source in nodes:
        predecessors = {n:[] for n in nodes}
        distances, counts, queue, order = {source:0}, dict.fromkeys(nodes,0.), [source], []
        counts[source]=1.
        for v in queue:
            order.append(v)
            for w in adjacency[v]:
                if w not in distances:
                    distances[w]=distances[v]+1
                    queue.append(w)
                if distances[w]==distances[v]+1:
                    counts[w]+=counts[v]
                    predecessors[w].append(v)
        dependencies = dict.fromkeys(nodes,0.)
        for w in reversed(order):
            for v in predecessors[w]:
                c=counts[v]/counts[w]*(1+dependencies[w])
                scores[v,w]+=c
                dependencies[v]+=c
    return [dict(id=edge_id(a,b), feeder=a, receiver=b, betweenness=scores[a,b],
                 reachable_targets=len(set(targets)&({b}|reachable(model,b)))) for a,b in pairs(model)]


def combination_analysis(session, single):
    config = session.config
    r = config['combination_fraction']
    pair_count=len(session.edges)*(len(session.edges)-1)//2
    if (pair_count+len(session.edges))*len(session.scenarios)>config['max_evaluations']:
        raise ModelError('完整双边分析超过声明重算预算；请减少显式基准或提高预算，不截断组合排名')
    all_pairs = list(combinations(session.edges,2))
    definitions = [dict(id=edge_id(a,b), changes=[(a,b,r)]) for a,b in session.edges]
    definitions += [dict(id='pair-'+digest(pair)[:16], changes=[(a,b,r) for a,b in pair]) for pair in all_pairs]
    experiment = session.experiment(definitions)
    single_ids = {edge_id(a,b) for a,b in session.edges}
    records = {(row['sample'],row['id']):row for row in experiment['records']}
    interactions = []
    for pair in all_pairs:
        pid = 'pair-'+digest(pair)[:16]
        for sample in experiment['common_baselines']:
            value = records[sample,pid]['loss']
            separate = math.fsum(records[sample,edge_id(a,b)]['loss'] for a,b in pair)
            interactions.append(dict(id=pid, sample=sample, edges=[list(e) for e in pair],
                                     joint_loss=value, sum_single_losses=separate, interaction=value-separate))
    experiment['pair_rankings'] = rank([s for s in experiment['summaries'] if s['id'] not in single_ids], 'mean_loss', config['tie_tolerance'])
    experiment['interactions'] = interactions
    # Use the same complete-case population for ranking at the curve fraction.
    singles = rank([s for s in experiment['summaries'] if s['id'] in single_ids], 'mean_loss', config['tie_tolerance'])
    lookup = {edge_id(a,b):(a,b) for a,b in session.edges}
    structures = structural_metrics(session.model,session.weights)
    budget = min(config['combination_budget'],len(session.edges))
    orders = {}
    adaptive_status='no_common_baselines'
    if singles:
        orders['static_loss'] = [lookup[s['id']] for s in singles][:budget]
        chosen = []
        adaptive_status='complete'
        for _ in range(budget):
            candidates = []
            invalid_candidate=False
            for edge in session.edges:
                if edge in chosen:
                    continue
                changes = [(a,b,r) for a,b in chosen+[edge]]
                responses = [session.response(s,changes) for s in session.scenarios if s['id'] in experiment['common_baselines']]
                if all(s['valid'] for s in responses):
                    candidates.append((statistics.fmean(s['loss'] for s in responses),edge))
                else:
                    invalid_candidate=True
            if invalid_candidate:
                adaptive_status='blocked_candidate_outside_common_domain'
                break
            if not candidates:
                break
            candidates.sort(key=lambda c:(-c[0],c[1]))
            chosen.append(candidates[0][1])
        orders['adaptive_greedy'] = chosen
    orders['betweenness'] = [(s['feeder'],s['receiver']) for s in sorted(structures,key=lambda s:(-s['betweenness'],s['feeder'],s['receiver']))][:budget]
    orders['target_reach'] = [(s['feeder'],s['receiver']) for s in sorted(structures,key=lambda s:(-s['reachable_targets'],s['feeder'],s['receiver']))][:budget]
    rng = random.Random(config['random_seed'])
    for i in range(config['random_repetitions']):
        order = list(session.edges)
        rng.shuffle(order)
        orders[f'random_{i+1}'] = order[:budget]
    definitions = [dict(id=f'{method}@{step}',changes=[(a,b,r) for a,b in order[:step]])
                   for method,order in orders.items() for step in range(len(order)+1)]
    curves = session.experiment(definitions)
    # Intersection with the original population used to select static/greedy orders.
    common = sorted(set(curves['common_baselines']) & set(experiment['common_baselines']))
    curves['common_baselines'] = common
    curves['status'] = 'rankable' if common else 'not_rankable'
    curves['summaries'] = [dict(id=d['id'], count=len(common), **_summary([s['loss'] for s in curves['records'] if s['id']==d['id'] and s['sample'] in common])) for d in definitions] if common else []
    curves['orders'] = {k:[list(e) for e in v] for k,v in orders.items()}
    curves['selection_baselines'] = experiment['common_baselines']
    curves['adaptive_status']=adaptive_status
    curves['selection_policy'] = 'orders selected on pair complete cases; final curve population is common intersection; no global optimality claim'
    curves['effective_budget'] = budget
    curves['excluded_from_curve_baselines']=sorted(set(s['id'] for s in session.scenarios)-set(common))
    return dict(**experiment, curves=curves, structures=structures,
                pair_search_complete=True, pair_count=len(all_pairs), optimality='exhaustive_pairs_only_not_general_budget_optimal')


def analyze(jobs, config, provenance=None):
    from .node_analysis import analyze_nodes
    from .graph_analysis import analyze as analyze_structure, from_model, compare
    if not isinstance(jobs,list) or not jobs:
        raise ModelError('分析须至少登记一个冻结模型')
    if len({j['id'] for j in jobs}) != len(jobs):
        raise ModelError('模型任务编号重复')
    counter = dict(evaluations=0)
    structure_cache={}
    reports = []
    for job in jobs:
        session = Session(job,config,counter)
        search = enumerate_paths(session.model,config)
        if job.get('task_conditioning'):
            collected=[];visits=0;complete=True
            for c in job['task_contexts']:
                own=deepcopy(config);own['targets']={t:config['targets'][t] for t in c['targets']};own['path_sources']=c['sources']
                own['max_paths']=max(0,config['max_paths']-len(collected));own['max_path_states']=max(0,config['max_path_states']-visits)
                from .task_conditioned import local_job
                part=enumerate_paths(local_job(job,c)['model'],own);visits+=part['visited_states'];complete=complete and part['search_complete']
                for p in part['paths']:p.update(id='path-'+digest([c['id'],p['nodes']])[:16],context_id=c['id'],task=c['task'],chain_id=c['chain_id'])
                collected.extend(part['paths'])
                if not complete:break
            search=dict(paths=collected,search_complete=complete,visited_states=visits,scope='task-bound propagation; no cross-task path concatenation')
        single = edge_rankings(session)
        paths = path_analysis(session,search)
        joint = combination_analysis(session,single)
        nodes_analysis = analyze_nodes(session, single['common_baselines'])
        for metric in joint['structures']:
            edge=[metric['feeder'],metric['receiver']]
            metric['enumerated_target_path_coverage']=sum(edge in p['edges'] for p in paths['paths'])
            metric['path_coverage_complete']=paths['search_complete']
        # Include every cached full-state recomputation for independent audit.
        reports.append(dict(id=job['id'], model_snapshot=deepcopy(job), weights=session.weights,
                            edges=single, paths=paths, combinations=joint, nodes_analysis=nodes_analysis,
                            states=list(session.cache.values())))
        own=reports[-1]
        own['structure']=analyze_structure(from_model(job['model'],job.get('mapping')),config['tie_tolerance'],cache=structure_cache)
        own['structure_comparison']=compare(own['structure'],own,config)
        from .route_criticality import analyze as analyze_routes
        own['route_criticality']=analyze_routes(job['model'],config,own['structure'],nodes_analysis,job.get('mapping'))
        if job.get('mapping',{}).get('sidecar',{}).get('policies',{}).get('node_identity')=='scenario_physical_capability':
            from .equipment_analysis import analyze as analyze_equipment
            own['equipment_analysis']=analyze_equipment(session,own['route_criticality'])
    result = dict(format_version='fdna-edge-analysis-1.0', status='complete', config_snapshot=deepcopy(config),
                  provenance=deepcopy(provenance or {}), jobs=reports, computation=counter,
                  policies=dict(refitted=False, clipping=False, edge_deletion=False, exclusive_path_attribution=False,
                                model_groups_pooled=False, causal_effect_established=False),
                  limits=['冻结模型中的供给质量情景，不是物理断链或真实因果。',
                          '局部路径增益只在唯一活动分支的小扰动范围内成立。',
                          '路径联合受损响应不等于路径独占贡献，有限损失不可直接相加。'])
    if any(j['edges']['status']!='rankable' for j in reports):
        result['status']='not_rankable'
    if any(j['nodes_analysis']['status']!='rankable' for j in reports):
        result['status']='not_rankable'
    if any(j.get('equipment_analysis',{}).get('status','rankable')!='rankable' for j in reports):
        result['status']='not_rankable'
    if any(not j['paths']['search_complete'] for j in reports):
        result['path_status']='truncated'
    else:
        result['path_status']='complete'
    result['computation']['structure_computations']=len(structure_cache)
    result['result_sha256'] = digest(result)
    return result
