"""Development-only candidate domain experiment over frozen joint inputs."""
from functools import lru_cache
from inspect import getsource
from itertools import chain
from time import perf_counter

from design import search
from task_flow.capacity_ledger import quantity


class ForwardDomains:
    """Filter on precedence and positive, additive attached capacity segments."""

    def __init__(self, doc, groups, metrics):
        started = perf_counter()
        self.metrics = metrics
        self.profile_queries = metrics.get('profile_queries', False)
        if self.profile_queries:
            metrics.update(query_seconds=0.0, query_calls=0, suffix_seconds=0.0,
                           cache_miss_seconds=0.0)
        for key in ('filtered_checks', 'filtered_before_node', 'empty_domains'):
            metrics[key] = 0
        limits = {
            row['resource_id']: quantity(row['limit']).as_integer_ratio()
            for row in (doc['policies'].get('multi_role_capacity') or {}).get('resources', ())
        }
        self.profiles = {}
        self.dependencies = {}
        for dependency in doc.get('dependencies', ()):
            key = dependency['before'], dependency['after']
            self.dependencies.setdefault(key, []).append(dependency['gap_s'])
        for candidate in chain.from_iterable(groups):
            key = self.key(candidate)
            if key in self.profiles:
                raise ValueError('experiment requires unique task and candidate identities')
            profile = {}
            attachment = candidate.get('execution', {}).get('capacity_ledger', {})
            for row in attachment.get('resources', ()):
                rid = row['resource_id']
                if rid not in limits:
                    continue
                segments = profile.setdefault(rid, [])
                for segment in row['segments']:
                    start, end = segment['start_ms'], segment['end_ms']
                    amount = quantity(segment['amount'])
                    if start > end:
                        raise ValueError('reversed attached capacity segment')
                    if start == end or not amount:
                        continue
                    numerator, denominator = amount.as_integer_ratio()
                    limit_numerator, limit_denominator = limits[rid]
                    segments.append((start, end, numerator * limit_denominator,
                                     denominator, limit_numerator))
            self.profiles[key] = (candidate, profile)
        check = self._profile_conflict if self.profile_queries else self._conflicts
        self.conflicts = lru_cache(maxsize=262144)(check)
        metrics['profile_seconds'] = perf_counter() - started

    def _profile_conflict(self, first, second):
        started = perf_counter()
        try:
            return self._conflicts(first, second)
        finally:
            self.metrics['cache_miss_seconds'] += perf_counter() - started

    @staticmethod
    def key(candidate):
        return candidate['task'], candidate['id']

    def _conflicts(self, first, second):
        a, left = self.profiles[first]
        b, right = self.profiles[second]
        for before, after in ((a, b), (b, a)):
            gaps = self.dependencies.get((before['task'], after['task']), ())
            if any(after['start_s'] < before['end_s'] + gap for gap in gaps):
                return True
        if len(left) > len(right):
            left, right = right, left
        # The production prefix checker adds all attached segments. Two
        # overlapping nonnegative contributions above the limit certify an
        # overload at that instant for every superset of the two chains.
        for rid, segments in left.items():
            for a_start, a_end, a_num, a_den, limit in segments:
                for b_start, b_end, b_num, b_den, _ in right.get(rid, ()):
                    if (a_start < b_end and b_start < a_end and
                            a_num * b_den + b_num * a_den > limit * a_den * b_den):
                        return True
        return False

    def allowed(self, prefix_keys, candidate):
        started = perf_counter() if self.profile_queries else None
        key = self.key(candidate)
        excluded = any(self.conflicts(*sorted((other, key))) for other in prefix_keys)
        if started is not None:
            self.metrics['query_seconds'] += perf_counter() - started
            self.metrics['query_calls'] += 1
        if excluded:
            self.metrics['filtered_checks'] += 1
            return False
        return True

    def bound_suffix(self, prefix_keys, domains):
        started = perf_counter() if self.profile_queries else None
        result = []
        for domain in domains:
            # Domains retain the baseline score/ID ordering. Find their
            # maxima lazily, and test membership as deeper nodes are visited.
            first = next((c for c in domain if self.allowed(prefix_keys, c)), None)
            if first is None:
                result = None
                break
            result.append(first['score'])
        if started is not None:
            self.metrics['suffix_seconds'] += perf_counter() - started
        return result


def experimental_search():
    """Derive an isolated search from the current baseline with guarded edits."""
    source = getsource(search.branch_and_bound)
    edits = (
        ('conflict_state_factory=None):',
         'conflict_state_factory=None, forward_metrics=None):'),
        ('    maxima = [max(c[\'score\'] for c in group) for group in groups]',
         '    forward = ForwardDomains(doc, groups, forward_metrics)'),
        ('    state = None', '    state = None\n    chosen_keys = []'),
        ('                if chosen: chosen.pop()',
         '                if chosen:\n                    chosen.pop()\n                    chosen_keys.pop()'),
        ("            stats['nodes'] += 1",
         "            if not forward.allowed(chosen_keys, candidate):\n"
         "                forward_metrics['filtered_before_node'] += 1\n"
         "                continue\n            stats['nodes'] += 1"),
        ("                upper = sum([c['score'] for c in prefix] + maxima[len(prefix):]) / len(groups)",
         "                prefix_keys = chosen_keys + [forward.key(candidate)]\n"
         "                remaining = forward.bound_suffix(prefix_keys, groups[len(prefix):])\n"
         "                if remaining is None:\n"
         "                    forward_metrics['empty_domains'] += 1\n"
         "                    continue\n"
         "                upper = sum([c['score'] for c in prefix] + remaining) / len(groups)"),
        ('                    chosen.append(candidate)',
         '                    chosen.append(candidate)\n                    chosen_keys.append(prefix_keys[-1])'),
        ("    stats['rejections'] =", "    forward_metrics['cache'] = forward.conflicts.cache_info()._asdict()\n"
         "    stats['rejections'] ="),
    )
    for old, new in edits:
        if source.count(old) != 1:
            raise RuntimeError(f'baseline search changed around {old!r}')
        source = source.replace(old, new)
    namespace = dict(vars(search), ForwardDomains=ForwardDomains)
    exec(compile(source, '<joint-forward-experiment>', 'exec'), namespace)
    return namespace['branch_and_bound']
