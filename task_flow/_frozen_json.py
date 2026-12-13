"""Owned JSON snapshots for local batches, not a cross-run cache."""
from copy import deepcopy


def _deny(*args,**kwargs):raise TypeError('batch input snapshot is read-only')


class FrozenDict(dict):
    __slots__=()
    __setitem__=__delitem__=clear=pop=popitem=setdefault=update=__ior__=_deny
    def __deepcopy__(self,memo):return {k:deepcopy(v,memo) for k,v in self.items()}


class FrozenList(list):
    __slots__=()
    __setitem__=__delitem__=append=extend=insert=pop=remove=reverse=sort=__iadd__=__imul__=_deny
    def __deepcopy__(self,memo):return [deepcopy(v,memo) for v in self]


def freeze(value):
    if isinstance(value,dict):return FrozenDict({k:freeze(v) for k,v in value.items()})
    if isinstance(value,list):return FrozenList(freeze(v) for v in value)
    if isinstance(value,tuple):return tuple(freeze(v) for v in value)
    if value is None or isinstance(value,(str,int,float,bool)):return value
    raise TypeError('batch snapshot requires JSON values')
