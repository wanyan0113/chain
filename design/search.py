"""Exact network search over scored candidates with additive objectives."""
from collections import Counter
import math


def branch_and_bound(groups, doc, conflict_check, *, cooperation_check=None, allow_incomplete=False,
                     conflict_state_factory=None):
    """Prune only monotone resource/precedence failures and optimistic bounds.

    The callback certifies monotone Table-10 prefix failures. Unknown
    prefixes must be expanded: a later known failure may settle them. By default
    audit even noncompetitive unknown completions. table10_score_bound opts into
    objective-focused search: unknowns block certification only if their score
    and deterministic tie-break can improve the best fully verified network.
    """
    from .engine import SearchLimitError
    groups = [sorted(group, key=lambda c: (-c['score'], c['id'])) for group in groups]
    maxima = [max(c['score'] for c in group) for group in groups]
    min_ids = [min(c['id'] for c in group) for group in groups]
    limit = doc['policies'].get('max_network_search_nodes', 1000000)
    stats = {'algorithm': 'branch_and_bound', 'candidate_combinations': math.prod(map(len, groups)),
             'counts_scope': 'visited_complete_candidates', 'evaluated': 0, 'feasible': 0,
             'nodes': 0, 'pruned_constraints': 0, 'pruned_bound': 0, 'rejections': [],
             'optimality': 'not_proven'}
    rejected = Counter()
    table10_reasons, table10_counts = {}, Counter()
    unknown_cooperation = False
    unknown_best = None
    score_bounds = cooperation_check is None or doc['policies'].get('table10_score_bound', False)
    if cooperation_check is not None:
        stats.update(score_bound_enabled=score_bounds, pruned_table10=0,
                     unknown_combinations_seen=0,
                     audit_scope=('optimality_relevant_combinations; score bounds may skip other combinations'
                                  if score_bounds else
                                  'visited_complete_combinations; definite-failure prefixes pruned'))
    best = None
    chosen = []
    # An explicit stack avoids depending on Python's recursion depth.
    stack = [(0, iter(groups[0]), None)]
    state = None
    try:
        while stack:
            depth, options, entry_mark = stack[-1]
            try:
                candidate = next(options)
            except StopIteration:
                stack.pop()
                if entry_mark is not None: state.rollback(entry_mark)
                if chosen: chosen.pop()
                continue
            stats['nodes'] += 1
            if stats['nodes'] > limit:
                if allow_incomplete:
                    stats.update(termination_reason='node_limit', search_complete=False)
                    break
                raise SearchLimitError(f'网络分支定界搜索节点超过显式上限 {limit}；未证明最优，不返回完整设计')
            prefix = chosen + [candidate]
            complete = len(prefix) == len(groups)
            if complete: stats['evaluated'] += 1
            if state is None and conflict_state_factory is not None:
                state = conflict_state_factory(doc)
            trial_mark = state.checkpoint() if state is not None else None
            try:
                if state is None:
                    conflicts = conflict_check(prefix, doc)
                else:
                    state.push(candidate)
                    conflicts = state.conflicts()
                # Preserve all complete-candidate and three-valued evidence.
                article = cooperation_check(prefix, doc) if cooperation_check is not None and (complete or not conflicts) else None
                if article is not None:
                    if complete and not conflicts and article['status'] == 'unknown':
                        unknown_cooperation = True
                        stats['unknown_combinations_seen'] += 1
                        key = (-sum(c['score'] for c in prefix) / len(groups), tuple(c['id'] for c in prefix))
                        if unknown_best is None or key < unknown_best: unknown_best = key
                    if article['status'] == 'fail' or (complete and article['status'] == 'unknown'):
                        conflicts.append({'code': 'TABLE10_' + article['status'].upper(), 'resource': 'parallel-groups'})
                        if not complete:
                            stats['pruned_table10'] += 1
                            for check in article.get('checks', []):
                                table10_counts[check['id']] += 1
                                table10_reasons[check['id']] = {key: check[key] for key in ('id', 'quote', 'source')}
                if conflicts:
                    stats['pruned_constraints'] += 1
                    rejected.update((c['code'], c.get('resource', f"{c.get('before')}->{c.get('after')}")) for c in conflicts)
                    continue
                if complete: stats['feasible'] += 1
                # Same ordered sum, upper bound and deterministic tie-break.
                upper = sum([c['score'] for c in prefix] + maxima[len(prefix):]) / len(groups)
                smallest_ids = tuple(c['id'] for c in prefix) + tuple(min_ids[len(prefix):])
                if score_bounds and best is not None and (upper < -best[0][0] or
                                        (upper == -best[0][0] and smallest_ids >= best[0][1])):
                    stats['pruned_bound'] += 1
                    continue
                if complete:
                    key = (-upper, tuple(c['id'] for c in prefix))
                    if best is None or key < best[0]: best = key, tuple(prefix), upper, article
                else:
                    chosen.append(candidate)
                    stack.append((depth + 1, iter(groups[depth + 1]), trial_mark))
                    trial_mark = None  # ownership belongs to the child frame
            finally:
                if trial_mark is not None: state.rollback(trial_mark)
    finally:
        if state is not None:
            try:
                while stack:
                    _, _, entry_mark = stack.pop()
                    if entry_mark is not None: state.rollback(entry_mark)
                if state.depth != 0 or state.mark_depth != 0:
                    raise RuntimeError('resource state leaked after search unwind')
            finally:
                state.close()
    stats['rejections'] = [{'code': code, 'resource': resource, 'count': count}
                           for (code, resource), count in sorted(rejected.items())]
    if cooperation_check is not None and score_bounds:
        # A visited unknown may predate a later, better incumbent. Reassess it
        # against the final result, including equal-score deterministic ties.
        unknown_cooperation = unknown_best is not None and (best is None or unknown_best < best[0])
        stats['unresolved_can_improve'] = unknown_cooperation
    interrupted = stats.get('search_complete') is False
    stats['optimality'] = 'not_proven' if interrupted or unknown_cooperation else 'proven' if best is not None else 'proven_infeasible'
    if allow_incomplete:
        stats.setdefault('search_complete', True)
        stats.setdefault('termination_reason', 'search_exhausted')
    if cooperation_check is not None:
        stats['table10_pruning'] = [dict(table10_reasons[key], count=count)
                                   for key, count in sorted(table10_counts.items())]
    return best, stats
