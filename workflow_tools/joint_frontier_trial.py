"""Isolated fixed-task-order branch-and-bound with resumable root subtrees."""
from collections import Counter, deque
from math import prod
from time import perf_counter


def search(groups, doc, conflict_check, *, cooperation_check=None, allow_incomplete=False,
           conflict_state_factory=None, quantum=None, width=None, time_budget=None,
           priority='score'):
    if cooperation_check or not allow_incomplete or not conflict_state_factory:
        raise ValueError('trial requires incremental checking, bounded results and no article rule')
    if quantum is not None and (quantum < 1 or not width or width < 1):
        raise ValueError('invalid root slice policy')
    start = perf_counter()
    def tension(candidate):
        rows = candidate.get('execution', {}).get('capacity_ledger', {}).get('resources', ())
        segments = [s for r in rows for s in r.get('segments', ()) if s.get('end_ms', 0)>s.get('start_ms', 0)]
        return len(rows), len(segments), sum(s.get('end_ms', 0)-s.get('start_ms', 0) for s in segments)
    if priority == 'conflict_first':
        pools = [sorted(g, key=lambda c: (-tension(c)[0], -tension(c)[1], -c['score'], c['id'])) for g in groups]
    else:
        pools = [sorted(g, key=lambda c: (-c['score'], c['id'])) for g in groups]
    n = len(pools)
    maxima = [g[0]['score'] for g in pools]
    minimum = [min(c['id'] for c in g) for g in pools]
    limit = doc['policies']['max_network_search_nodes']
    state = conflict_state_factory(doc)
    best = None
    counts = Counter(nodes=0, evaluated=0, feasible=0, pruned_constraints=0, pruned_bound=0)
    rejected = Counter()
    pending = deque()
    roots = []
    unstarted = 0
    slices = 0
    restored = 0
    improvements = []

    def bound(prefix, depth, candidate):
        return sum([c['score'] for c in prefix] + [candidate['score']] + maxima[depth+1:]) / n

    def pop_finished(frames, prefix, marks):
        while frames:
            depth = len(frames)-1
            if frames[depth] < (1 if depth==0 else len(pools[depth])):
                break
            frames.pop()
            if prefix:
                prefix.pop()
                state.rollback(marks.pop())

    try:
        while counts['nodes'] < limit and (pending or unstarted < len(pools[0])):
            if time_budget is not None and perf_counter()-start >= time_budget:
                break
            if unstarted < len(pools[0]) and len(pending) < (width or 1):
                root = unstarted
                unstarted += 1
                prefix, frames = [], [0]
                roots.append(dict(rank=root+1, nodes=0, feasible=0))
            else:
                root, prefix, frames = pending.popleft()
            marks = []
            slices += 1
            stop = min(limit, counts['nodes'] + (quantum or limit))
            try:
                for c in prefix:
                    marks.append(state.checkpoint())
                    state.push(c)
                    first = (state.first_conflict() if hasattr(state, 'first_conflict') else
                             (state.conflicts()[0] if state.conflicts() else None))
                    if first:
                        raise RuntimeError('restored a conflicting prefix')
                    restored += 1
                while frames and counts['nodes'] < stop:
                    if time_budget is not None and perf_counter()-start >= time_budget:
                        break
                    depth = len(prefix)
                    j = root if depth==0 else frames[-1]
                    c = pools[depth][j]
                    frames[-1] += 1
                    counts['nodes'] += 1
                    roots[root]['nodes'] += 1
                    complete = depth+1 == n
                    if complete:
                        counts['evaluated'] += 1
                    trial = state.checkpoint()
                    try:
                        state.push(c)
                        first = (state.first_conflict() if hasattr(state, 'first_conflict') else
                                 (state.conflicts()[0] if state.conflicts() else None))
                        failures = [first] if first else []
                        if failures:
                            counts['pruned_constraints'] += 1
                            rejected.update((e['code'], e.get('resource', f"{e.get('before')}->{e.get('after')}")) for e in failures)
                        else:
                            if complete:
                                counts['feasible'] += 1
                                roots[root]['feasible'] += 1
                            upper = bound(prefix, depth, c)
                            ids = tuple(x['id'] for x in prefix)+(c['id'],)
                            key = (-upper, ids+tuple(minimum[depth+1:]))
                            if best and key >= best[0]:
                                counts['pruned_bound'] += 1
                            elif complete:
                                best = key, tuple(prefix+[c]), upper, None
                                improvements.append(dict(node=counts['nodes'], score=upper,
                                                         rank=root+1, seconds=perf_counter()-start))
                            else:
                                prefix.append(c)
                                frames.append(0)
                                marks.append(trial)
                                trial = None
                    finally:
                        if trial is not None:
                            state.rollback(trial)
                    pop_finished(frames, prefix, marks)
                if frames:
                    pending.append((root,prefix,frames))
            finally:
                while marks:
                    state.rollback(marks.pop())
    finally:
        state.close()

    # Each open frame represents the unvisited siblings at that depth.
    # Their first remaining candidate has the highest score in that suffix.
    remaining = []
    if unstarted < len(pools[0]):
        remaining.append(bound([],0,pools[0][unstarted]))
    for root,prefix,frames in pending:
        for depth,index in enumerate(frames):
            if index < (1 if not depth else len(pools[depth])):
                remaining.append(bound(prefix[:depth],depth,pools[depth][root if not depth else index]))
    complete = not remaining
    if not complete:
        # Same sentinel as design.search: the next trial trips the guard.
        counts['nodes'] += 1
    score = best[2] if best else None
    ceiling = max(remaining,default=None)
    stats = dict(counts, algorithm='experimental_root_slices', candidate_combinations=prod(map(len,pools)),
                 search_seconds=perf_counter()-start,
                 counts_scope='visited_complete_candidates', search_complete=complete,
                 termination_reason='search_exhausted' if complete else 'node_limit',
                 optimality=('proven' if best else 'proven_infeasible') if complete else 'not_proven',
                 rejections=[dict(code=k,resource=r,count=v) for (k,r),v in sorted(rejected.items())],
                 frontier=dict(remaining_upper=ceiling, incumbent=score, open_ranges=len(remaining),
                               gap=None if score is None else max(0.,(ceiling if ceiling is not None else score)-score),
                               roots=roots, restores=restored, slices=slices, quantum=quantum, width=width,
                               time_budget=time_budget, priority=priority,
                               improvements=improvements))
    return best,stats
