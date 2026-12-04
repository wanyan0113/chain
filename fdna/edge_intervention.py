"""Explicit receiver-specific supply quality loss, without deleting dependencies."""
import math

from .model import ModelError


def prepare(model, intervention):
    if intervention is None:
        return {}
    if (not isinstance(intervention, dict) or set(intervention) != {'basis', 'edges'}
            or not isinstance(intervention['basis'], str) or not intervention['basis'].strip()
            or not isinstance(intervention['edges'], list) or not intervention['edges']):
        raise ModelError('边干预须明确basis及非空edges数组')
    known = {(e['feeder'], e['receiver']) for e in model['edges']}
    result = {}
    for edge in intervention['edges']:
        if not isinstance(edge, dict) or set(edge) != {'feeder', 'receiver', 'retained_fraction'}:
            raise ModelError('边干预须且仅含feeder、receiver、retained_fraction')
        if not all(isinstance(edge[k], str) for k in ('feeder', 'receiver')):
            raise ModelError('边端点须为编号字符串')
        key = edge['feeder'], edge['receiver']
        r = edge['retained_fraction']
        if key not in known or key in result:
            raise ModelError('边干预引用未知、自环或重复边')
        if isinstance(r, bool) or not isinstance(r, (float, int)) or not math.isfinite(r) or not 0 <= r <= 1:
            raise ModelError('边保留比例须在[0,1]内')
        result[key] = r
    return result


def supply(edge, upstream, fractions):
    """Keep unknown/outside upstream explicit, including when multiplied by zero."""
    key = edge['feeder'], edge['receiver']
    if key not in fractions:
        return upstream, {}, []
    r = fractions[key]
    evidence = dict(upstream_operability=upstream, retained_fraction=r)
    if upstream is not None and (not math.isfinite(upstream) or not 0 <= upstream <= 100):
        return None, evidence, [dict(code='EDGE_INPUT_OUTSIDE_SE_RANGE', feeder=key[0], receiver=key[1], value=upstream)]
    return None if upstream is None else r * upstream, evidence, []
