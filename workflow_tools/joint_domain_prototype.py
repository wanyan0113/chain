"""Isolated search prototype with lazy candidate domain propagation."""
from dataclasses import dataclass
from itertools import chain
from time import perf_counter
from typing import Callable

from design.search import branch_and_bound


@dataclass(frozen=True)
class PrecedenceConflict:
    earlier_end: float
    later_start: float
    gap: float

    def proves_conflict(self):
        return self.later_start < self.earlier_end + self.gap


@dataclass(frozen=True)
class AdditiveCapacityConflict:
    first_span: tuple[int, int]
    second_span: tuple[int, int]
    first_amount: int
    second_amount: int
    limit: int

    def proves_conflict(self):
        a, b = self.first_span, self.second_span
        return (max(a[0], b[0]) < min(a[1], b[1]) and
                min(self.first_amount, self.second_amount) >= 0 and
                self.first_amount + self.second_amount > self.limit)


# An adapter must use a fixed precedence edge or one common additive resource
# with exact units. The evidence must remain true when other candidates join.
ConflictEvidence = PrecedenceConflict | AdditiveCapacityConflict
EvidenceProvider = Callable[[dict, dict], ConflictEvidence | None]


class SearchInterrupted(Exception):
    """A cooperative budget expired before an operation began."""


class PropagationBudget:
    def __init__(self, limit, deadline):
        self.limit = limit
        self.deadline = deadline
        self.reads = 0

    def check_time(self):
        if self.deadline is not None and perf_counter() >= self.deadline:
            raise SearchInterrupted('wall_limit')

    def read(self):
        self.check_time()
        if self.limit is not None and self.reads >= self.limit:
            raise SearchInterrupted('propagation_limit')
        self.reads += 1


def precedence_evidence(doc) -> EvidenceProvider:
    gaps = {}
    for edge in doc.get('dependencies', ()):
        key = edge['before'], edge['after']
        gaps[key] = max(edge['gap_s'], gaps.get(key, edge['gap_s']))

    def evidence(first, second):
        for before, after in ((first, second), (second, first)):
            gap = gaps.get((before['task'], after['task']))
            if gap is not None:
                proof = PrecedenceConflict(before['end_s'], after['start_s'], gap)
                if proof.proves_conflict():
                    return proof
        return None

    return evidence


class Domain:
    """A memoized ordered stream with separate cursors for each consumer."""

    def __init__(self, source, *, parent=None, keep=None, budget=None):
        self.source = iter(source)
        self.parent = parent
        self.keep = keep
        self.budget = budget
        self.parent_index = 0
        self.accepted = []
        self.read_complete = False
        self.interrupted = False

    @property
    def status(self):
        if self.interrupted:
            return 'incomplete'
        if self.read_complete:
            return 'complete' if self.accepted else 'exhausted'
        return 'active'

    def interrupt(self):
        if not self.read_complete:
            self.interrupted = True
            self.source = iter(())

    def __iter__(self):
        index = 0
        while True:
            candidate = self.at(index)
            if candidate is None:
                return
            yield candidate
            index += 1

    def at(self, index):
        requests = [(self, index)]
        while requests:
            domain, wanted = requests[-1]
            if wanted < len(domain.accepted) or domain.read_complete:
                requests.pop()
                continue
            if domain.interrupted:
                raise RuntimeError('interrupted domain cannot certify exhaustion')
            parent = domain.parent
            if parent is None:
                if domain.budget is not None:
                    domain.budget.read()
                candidate = next(domain.source, None)
                if candidate is None:
                    domain.read_complete = True
                else:
                    domain.accepted.append(candidate)
                continue
            position = domain.parent_index
            if position < len(parent.accepted):
                if domain.budget is not None:
                    domain.budget.read()
                candidate = parent.accepted[position]
                domain.parent_index += 1
                if domain.keep(candidate):
                    domain.accepted.append(candidate)
            elif parent.read_complete:
                domain.read_complete = True
            else:
                requests.append((parent, position))
        return self.accepted[index] if index < len(self.accepted) else None

    def restrict(self, selected, evidence, metrics):
        def compatible(candidate):
            metrics['decisions'] += 1
            proof = evidence(selected, candidate)
            if proof is None:
                return True
            if not isinstance(proof, (PrecedenceConflict, AdditiveCapacityConflict)):
                raise TypeError('adapter returned an unsupported evidence type')
            if not proof.proves_conflict():
                return True
            metrics['rejected'] += 1
            return False
        return Domain((), parent=self, keep=compatible, budget=self.budget)


@dataclass
class Frame:
    domains: tuple[Domain, ...]
    options: object
    mark: object = None


def search_domains(groups, doc, conflict_check, *, evidence: EvidenceProvider | None = None,
                   state_factory=None, cooperation_check=None, propagation_limit=None, deadline=None):
    """Replay the baseline order with lazy domain views for supported protocols."""
    metrics = dict(decisions=0, rejected=0, empty_domains=0, incomplete_domains=0)
    if evidence is None or cooperation_check is not None or not groups or any(not g for g in groups):
        if not groups or any(not g for g in groups):
            return None, dict(optimality='proven_infeasible', nodes=0, evaluated=0,
                              search_complete=True, termination_reason='empty_task_pool'), metrics
        best, stats = branch_and_bound(groups, doc, conflict_check, cooperation_check=cooperation_check,
                                      allow_incomplete=True, conflict_state_factory=state_factory)
        return best, stats, metrics

    ordered = [sorted(group, key=lambda candidate: (-candidate['score'], candidate['id']))
               for group in groups]
    min_ids = tuple(min(candidate['id'] for candidate in group) for group in ordered)
    budget = PropagationBudget(propagation_limit, deadline)
    roots = tuple(Domain(group, budget=budget) for group in ordered)
    stack = [Frame(roots, iter(roots[0]))]
    selected = []
    best = None
    limit = doc['policies'].get('max_network_search_nodes', 1000000)
    stats = dict(nodes=0, evaluated=0, feasible=0, pruned_constraints=0, pruned_bound=0,
                 search_complete=True, termination_reason='search_exhausted')
    state = None
    pending_children = ()
    try:
        while stack:
            budget.check_time()
            frame = stack[-1]
            candidate = next(frame.options, None)
            if candidate is None:
                stack.pop()
                if frame.mark is not None:
                    state.rollback(frame.mark)
                if selected:
                    selected.pop()
                continue
            stats['nodes'] += 1
            if stats['nodes'] > limit:
                raise SearchInterrupted('node_limit')
            prefix = selected + [candidate]
            complete = len(prefix) == len(groups)
            if complete:
                stats['evaluated'] += 1
            if state is None and state_factory is not None:
                state = state_factory(doc)
            mark = state.checkpoint() if state is not None else None
            try:
                if state is None:
                    conflicts = conflict_check(prefix, doc)
                else:
                    state.push(candidate)
                    conflicts = state.conflicts()
                if conflicts:
                    stats['pruned_constraints'] += 1
                    continue
                pending_children = children = tuple(domain.restrict(candidate, evidence, metrics)
                                                    for domain in frame.domains[1:])
                leaders = []
                for child in children:
                    first = next(iter(child), None)
                    if first is None:
                        assert child.status == 'exhausted'
                        metrics['empty_domains'] += 1
                        break
                    leaders.append(first)
                else:
                    if complete:
                        stats['feasible'] += 1
                    upper = sum(c['score'] for c in chain(prefix, leaders)) / len(groups)
                    lowest_ids = tuple(c['id'] for c in prefix) + min_ids[len(prefix):]
                    if best is not None and (-upper, lowest_ids) >= best[0]:
                        stats['pruned_bound'] += 1
                        continue
                    if complete:
                        best = (-upper, lowest_ids), tuple(prefix), upper, None
                    else:
                        selected.append(candidate)
                        stack.append(Frame(children, iter(children[0]), mark))
                        mark = None
                pending_children = ()
            finally:
                if mark is not None:
                    state.rollback(mark)
    except SearchInterrupted as stop:
        stats.update(search_complete=False, termination_reason=str(stop))
        for domain in chain(pending_children, *(frame.domains for frame in reversed(stack))):
            domain.interrupt()
            if domain.status == 'incomplete':
                metrics['incomplete_domains'] += 1
    finally:
        if state is not None:
            try:
                for frame in reversed(stack):
                    if frame.mark is not None:
                        state.rollback(frame.mark)
            finally:
                state.close()
    stats['optimality'] = ('not_proven' if not stats['search_complete'] else
                           'proven' if best is not None else 'proven_infeasible')
    metrics['domain_reads'] = budget.reads
    return best, stats, metrics
