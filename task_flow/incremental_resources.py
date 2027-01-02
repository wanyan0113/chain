"""Search-local transactional resources; stateless checkers stay independent.

No candidate feasibility or cross-call cache. Events retain their original
values and ordering rules; only changed constraint units are rescanned.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal, getcontext, localcontext
from time import perf_counter

from design.plans import prepare_resource_indexes, resource_usage
from ._frozen_json import freeze
from .capacity_ledger import quantity, decimal_text, check


def _numeric_context():
    c = getcontext()
    return (c.prec, c.rounding, c.Emin, c.Emax, c.clamp,
            tuple(sorted((str(k), v) for k, v in c.traps.items())))


class PrefixResourceState:
    def __init__(self, scene, *, diagnostics=None):
        start = perf_counter()
        self.__scene = freeze(dict(artifacts=scene['artifacts'],
            resource_groups=scene.get('resource_groups', []), dependencies=scene.get('dependencies', []),
            policies={k: v for k, v in scene.get('policies', {}).items()
                      if k in ('physical_resource_mode', 'multi_role_capacity')}))
        self.__indexes = prepare_resource_indexes(self.__scene)
        self.__artifacts = self.__indexes.artifacts
        self.__context = _numeric_context()
        self.__closed = False
        self.__closed_depth = self.__closed_mark_depth = None
        self.__version = 0
        self.__marks = []
        self.__history = []
        self.__tasks = []
        self.__events = {a: () for a in self.__artifacts}
        self.__uses = Counter()
        self.__multi = {}
        self.__scopes = set()
        self.__units = {}
        self.__reverse = defaultdict(list)
        self.__cache = {}
        self.__dirty = set()
        for alias, artifact in self.__artifacts.items():
            self._unit(('artifact', alias), (alias,), artifact)
        for i, group in enumerate(self.__scene['resource_groups']):
            self._unit(('group', i), tuple(group['artifacts']), group)
        if self.__indexes.physical is not None:
            for uid, record in self.__indexes.physical[1].items():
                self._unit(('physical', uid), self.__indexes.aliases[uid], record['artifact'])
        model = self.__scene['policies'].get('multi_role_capacity')
        self.__resources = ({r['resource_id']: r for r in model['resources']}
                            if 'multi_role_capacity' in self.__scene['policies'] else None)
        self.__sink = diagnostics
        self.__metrics = dict(format_version='incremental-resource-diagnostics-1.0',
            mode='incremental_v1', preparation_seconds=perf_counter()-start,
            push_seconds=0.0, check_seconds=0.0, rollback_seconds=0.0,
            pushes=0, checks=0, rollbacks=0, failed_pushes=0,
            new_legacy_events=0, new_multi_events=0, undone_legacy_events=0, undone_multi_events=0,
            inventory_updates=0, undone_inventory_updates=0, scope_updates=0, undone_scope_updates=0,
            failed_push_undone_events=0,
            rescanned_units={}, distributions={}, max_depth=0)

    def _observe(self, name, value):
        row = self.__metrics['distributions'].setdefault(name,
            dict(calls=0,total=0,min=value,max=value,histogram={}))
        row['calls'] += 1
        row['total'] += value
        row['min'] = min(row['min'],value)
        row['max'] = max(row['max'],value)
        key = str(value)
        row['histogram'][key] = row['histogram'].get(key,0)+1

    def _unit(self, key, aliases, declaration):
        self.__units[key] = (aliases, declaration)
        self.__dirty.add(key)
        for alias in aliases:
            self.__reverse[alias].append(key)

    def _open(self):
        check(not self.__closed, 'resource state is closed')
        check(_numeric_context() == self.__context, 'resource numeric context changed; create a new state')

    @property
    def depth(self):
        return len(self.__history)

    @property
    def mark_depth(self):
        return len(self.__marks)

    def checkpoint(self):
        self._open()
        mark = object()  # no externally writable checkpoint metadata
        self.__marks.append((mark, self.depth, self.__cache.copy(), self.__dirty.copy(), self.__version))
        return mark

    def push(self, candidate):
        self._open()
        start = perf_counter()
        position, old_dirty, version = self.depth, self.__dirty, self.__version
        previous_metrics = self.__metrics
        entry = None
        try:
            # Build and validate all deltas before changing owned state.
            task = {k: deepcopy(candidate[k]) for k in ('task', 'start_s', 'end_s') if k in candidate}
            task['task'] = candidate['task']
            self._dependencies(self.__tasks + [task])
            events = defaultdict(list)
            uses = {}
            for item in resource_usage(candidate, self.__artifacts):
                alias = item['artifact']
                self.__events[alias]  # same unknown-artifact rejection
                events[alias].extend([(item['start_s'], item['capacity']), (item['end_s'], -item['capacity'])])
                uses[alias] = uses.get(alias, self.__uses[alias]) + item['inventory']
            multi = defaultdict(list)
            scopes = set()
            if self.__resources is not None:
                check('execution' in candidate and 'capacity_ledger' in candidate['execution'],
                    'multi-role capacity requires the new execution ledger; legacy output cannot be reused')
                attachment = candidate['execution']['capacity_ledger']
                scopes = {w['scope_id'] for w in attachment['works']}
                check(not scopes.intersection(self.__scopes), 'same candidate work scope combined more than once')
                for row in attachment['resources']:
                    rid = row['resource_id']
                    check(rid in self.__resources, 'unknown attached capacity resource')
                    for segment in row['segments']:
                        multi[rid].extend([(segment['start_ms'], quantity(segment['amount'])),
                                          (segment['end_ms'], -quantity(segment['amount']))])
            old_events = {a: self.__events[a] for a in events}
            old_uses = {a: (a in self.__uses, self.__uses[a]) for a in uses}
            old_multi = {r: self.__multi.get(r) for r in multi}
            dirty = {u for a in events.keys() | uses.keys() for u in self.__reverse[a]}
            dirty.update(('multi', r) for r in multi)
            # No input parsing or numeric arithmetic in the commit section.
            new_events = {a: self.__events[a] + tuple(v) for a, v in events.items()}
            new_uses = uses
            new_multi = {r: self.__multi.get(r, ()) + tuple(v) for r, v in multi.items()}
            entry = (old_events, old_uses, old_multi, scopes)
            # Transactional diagnostics too: a recording failure cannot leave
            # a pushed candidate behind or a partially updated histogram.
            metrics = previous_metrics.copy()
            metrics['distributions'] = previous_metrics['distributions'].copy()
            if 'new_events_per_push' in metrics['distributions']:
                row = metrics['distributions']['new_events_per_push'].copy()
                row['histogram'] = row['histogram'].copy()
                metrics['distributions']['new_events_per_push'] = row
            new_dirty = self.__dirty | dirty
            self.__history.append(entry)
            self.__events.update(new_events)
            for a, value in new_uses.items(): self.__uses[a] = value
            self.__multi.update(new_multi)
            self.__scopes.update(scopes)
            self.__tasks.append(task)
            self.__dirty = new_dirty
            self.__version += 1
            self.__metrics = metrics
            self.__metrics['pushes'] += 1
            self.__metrics['new_legacy_events'] += sum(map(len, events.values()))
            self.__metrics['new_multi_events'] += sum(map(len, multi.values()))
            self.__metrics['inventory_updates'] += len(uses)
            self.__metrics['scope_updates'] += len(scopes)
            self.__metrics['max_depth'] = max(self.__metrics['max_depth'], self.depth)
            self._observe('new_events_per_push',sum(map(len,events.values()))+sum(map(len,multi.values())))
        except Exception:
            undone = 0
            if entry is not None and self.depth > position:
                old_events, old_uses, old_multi, scopes = entry
                for a, old in old_events.items():
                    undone += max(0,len(self.__events[a])-len(old))
                    self.__events[a] = old
                for a, (present, old) in old_uses.items():
                    if present: self.__uses[a] = old
                    else: self.__uses.pop(a,None)
                for r, old in old_multi.items():
                    undone += max(0,len(self.__multi.get(r,()))-(len(old) if old is not None else 0))
                    if old is None: self.__multi.pop(r,None)
                    else: self.__multi[r] = old
                self.__scopes.difference_update(scopes)
                del self.__history[position:]
                del self.__tasks[position:]
            self.__dirty, self.__version = old_dirty, version
            self.__metrics = previous_metrics
            self.__metrics['failed_pushes'] += 1
            self.__metrics['failed_push_undone_events'] += undone
            raise
        finally:
            self.__metrics['push_seconds'] += perf_counter()-start

    def _dependencies(self, tasks):
        chosen = {c['task']: c for c in tasks}
        return [dict(code='PRECEDENCE', **d) for d in self.__scene['dependencies']
                if d['before'] in chosen and d['after'] in chosen
                and chosen[d['after']]['start_s'] < chosen[d['before']]['end_s'] + d['gap_s']]

    def _scan(self, key):
        kind, identifier = key
        if kind == 'multi':
            changes = self.__multi[identifier]
            resource = self.__resources[identifier]
            scale = min(0, min(v.as_tuple().exponent for _, v in changes))
            largest = max(0, max(v.adjusted() for _, v in changes))
            limit = quantity(resource['limit'])
            active = Decimal(0)
            with localcontext() as context:
                context.prec = max(28, largest-scale+len(str(len(changes)))+3)
                for t, delta in sorted(changes):
                    active += delta
                    if active > limit:
                        return [dict(code='MULTI_ROLE_CAPACITY', resource=identifier, uid=resource['uid'],
                            kind=resource['kind'], start_s=t/1000, amount=decimal_text(active),
                            limit=resource['limit'], unit=resource['unit'])]
            return []
        aliases, declaration = self.__units[key]
        active = 0
        exceeded = False
        for _, delta in sorted(event for a in aliases for event in self.__events[a]):
            active += delta
            if active > declaration['capacity']:
                exceeded = True
                break
        codes = {'artifact': 'CAPACITY', 'group': 'GROUP_CAPACITY', 'physical': 'PHYSICAL_CAPACITY'}
        label = declaration['id'] if kind == 'group' else identifier
        result = [dict(code=codes[kind], resource=label)] if exceeded else []
        if kind != 'group' and declaration['consumable']:
            count = (self.__uses[identifier] if kind == 'artifact' else sum(self.__uses[a] for a in aliases))
            if count > declaration['inventory']:
                result.append(dict(code='INVENTORY' if kind == 'artifact' else 'PHYSICAL_INVENTORY', resource=label))
        return result

    def conflicts(self):
        result = self._conflict_result()
        return deepcopy(result)

    def has_conflicts(self):
        return bool(self._conflict_result())

    def first_conflict(self):
        result = self._conflict_result()
        return result[0] if result else None

    def _conflict_result(self):
        self._open()
        start = perf_counter()
        try:
            # Cache replacement is transactional, including a failed scan.
            ordered = list(self.__units) + [('multi', r) for r in self.__multi]
            fresh = {u: self._scan(u) for u in ordered if u in self.__dirty}
            result = self._dependencies(self.__tasks)
            for u in self.__units:
                result.extend(fresh[u] if u in fresh else self.__cache[u])
            for rid in self.__multi:  # first-encounter order, not sorted resource IDs
                u = ('multi', rid)
                result.extend(fresh[u] if u in fresh else self.__cache[u])
            self.__cache.update(fresh)
            for kind, _ in self.__dirty:
                counts = self.__metrics['rescanned_units']
                counts[kind] = counts.get(kind, 0) + 1
            self.__dirty.clear()
            self.__metrics['checks'] += 1
            self._observe('rescanned_units_per_check',len(fresh))
            return result
        finally:
            self.__metrics['check_seconds'] += perf_counter()-start

    def rollback(self, mark):
        # Cleanup must also work after an unexpected external Decimal change.
        check(not self.__closed, 'resource state is closed')
        check(bool(self.__marks) and self.__marks[-1][0] is mark, 'expected current resource checkpoint')
        _, position, cache, dirty, _ = self.__marks[-1]
        start = perf_counter()
        before = self.__metrics['undone_legacy_events']+self.__metrics['undone_multi_events']
        while self.depth > position:
            old_events, old_uses, old_multi, scopes = self.__history.pop()
            for a, old in old_events.items():
                self.__metrics['undone_legacy_events'] += len(self.__events[a])-len(old)
                self.__events[a] = old
            for a, (present, old) in old_uses.items():
                if present: self.__uses[a] = old
                else: self.__uses.pop(a, None)
            for r, old in old_multi.items():
                self.__metrics['undone_multi_events'] += len(self.__multi[r])-(len(old) if old is not None else 0)
                if old is None: self.__multi.pop(r)
                else: self.__multi[r] = old
            self.__metrics['undone_inventory_updates'] += len(old_uses)
            self.__metrics['undone_scope_updates'] += len(scopes)
            self.__scopes.difference_update(scopes)
            self.__tasks.pop()
        self.__cache = cache
        self.__dirty = dirty
        self.__marks.pop()
        self.__version += 1
        self.__metrics['rollbacks'] += 1
        self._observe('undone_events_per_rollback',
            self.__metrics['undone_legacy_events']+self.__metrics['undone_multi_events']-before)
        self.__metrics['rollback_seconds'] += perf_counter()-start

    def diagnostics(self):
        return deepcopy(dict(self.__metrics,
            final_depth=self.__closed_depth if self.__closed else self.depth,
            final_mark_depth=self.__closed_mark_depth if self.__closed else self.mark_depth,
            interpretation='nested wall measurements; count event pairs separately; not a RAM measurement'))

    def close(self):
        if self.__closed: return
        self.__closed_depth,self.__closed_mark_depth = self.depth,self.mark_depth
        try:
            if self.__sink is not None: self.__sink.update(self.diagnostics())
        finally:
            self.__marks.clear()
            self.__history.clear()
            self.__tasks.clear()
            self.__events.clear()
            self.__uses.clear()
            self.__multi.clear()
            self.__scopes.clear()
            self.__cache.clear()
            self.__dirty.clear()
            self.__units.clear()
            self.__reverse.clear()
            self.__scene = self.__indexes = self.__resources = None
            self.__artifacts = {}
            self.__closed = True
