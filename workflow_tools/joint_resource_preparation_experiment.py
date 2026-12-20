"""Isolated comparison of candidate preparation and limit reuse."""
from textwrap import indent

from task_flow import incremental_resources as module
from workflow_tools.diagnose_joint_runtime import without_statistics


PREPARATION = '''
    def _prepared_candidate(self, candidate):
        key = id(candidate)
        cached = self._preparation_cache.get(key)
        if cached is not None:
            return cached[1]
        task = {k: deepcopy(candidate[k]) for k in ('task', 'start_s', 'end_s') if k in candidate}
        task['task'] = candidate['task']
        events = defaultdict(list)
        inventory = []
        for item in resource_usage(candidate, self.__artifacts):
            alias = item['artifact']
            self.__events[alias]
            events[alias].extend(((item['start_s'], item['capacity']),
                                  (item['end_s'], -item['capacity'])))
            inventory.append((alias, item['inventory']))
        multi = defaultdict(list)
        scopes = set()
        if self.__resources is not None:
            check('execution' in candidate and 'capacity_ledger' in candidate['execution'],
                  'multi-role capacity requires the new execution ledger; legacy output cannot be reused')
            attachment = candidate['execution']['capacity_ledger']
            scopes = {w['scope_id'] for w in attachment['works']}
            for row in attachment['resources']:
                rid = row['resource_id']
                check(rid in self.__resources, 'unknown attached capacity resource')
                for segment in row['segments']:
                    amount = quantity(segment['amount'])
                    multi[rid].extend(((segment['start_ms'], amount),
                                       (segment['end_ms'], -amount)))
        result = (task, events, tuple(inventory), multi, frozenset(scopes))
        # The frozen pool owns these objects throughout the search. Holding
        # the candidate also prevents Python from recycling its identity.
        self._preparation_cache[key] = (candidate, result)
        return result
'''


def make_state(*, preparation=False, limits=False):
    """Build a fresh class from the no-diagnostics baseline for frozen pools."""
    baseline, _, source, _ = without_statistics()
    if not preparation and not limits:
        return baseline

    def replace_once(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise RuntimeError(f'baseline changed around {old!r}')
        source = source.replace(old, new)

    init = '        self.__indexes = prepare_resource_indexes(self.__scene)'
    if preparation:
        replace_once(init, init + '\n        self._preparation_cache = {}')
        start = source.index("            task = {k: deepcopy(candidate[k])")
        end = source.index('            old_events = ', start)
        source = source[:start] + indent(
            "task, events, inventory, multi, scopes = self._prepared_candidate(candidate)\n"
            "self._dependencies(self.__tasks + [task])\n"
            "check(not scopes.intersection(self.__scopes), 'same candidate work scope combined more than once')\n"
            "uses = {}\n"
            "for alias, amount in inventory:\n"
            "    uses[alias] = uses.get(alias, self.__uses[alias]) + amount\n", ' '*12
        ) + source[end:]
        replace_once('    def _dependencies(self, tasks):', PREPARATION + '\n    def _dependencies(self, tasks):')
    if limits:
        replace_once(init, init + '\n        self._limit_cache = {}')
        replace_once("            limit = quantity(resource['limit'])",
                     "            if identifier not in self._limit_cache:\n"
                     "                self._limit_cache[identifier] = quantity(resource['limit'])\n"
                     "            limit = self._limit_cache[identifier]")
    namespace = dict(vars(module))
    exec(compile(source, '<joint-resource-preparation-experiment>', 'exec'), namespace)
    return namespace['PrefixResourceState']
