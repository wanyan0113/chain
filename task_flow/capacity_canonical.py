"""Exact canonical bytes for the opt-in capacity model, not legacy identity.

The caller owns the payload whitelist. No fields are silently removed. Hashes
include a normative version/type envelope; canonical_bytes exposes exact vectors.
"""
from decimal import Decimal
import hashlib
import json

from .capacity_ledger import check, decimal_text, quantity


VERSION = 'capacity-ledger-canonical-v1'
UNORDERED = {'works': ('scope_id', 'work_id'), 'participants': ('participant_id',),
             'demands': ('scope_id', 'demand_id'), 'resources': ('resource_id',),
             'rules': ('resource_id',)}
SETS = {'roles', 'functions', 'participant_refs', 'parent_revision_ids'}
QUANTITIES = {'amount', 'limit', 'work_slot_amount'}


def loads(text):
    def pairs(items):
        result = {}
        for k, v in items:
            check(k not in result, 'duplicate JSON key')
            result[k] = v
        return result
    def invalid(value):
        raise ValueError('nonfinite JSON number: ' + value)
    return json.loads(text, parse_float=Decimal, parse_constant=invalid, object_pairs_hook=pairs)


def canonical_bytes(value):
    encode_string=json.JSONEncoder(ensure_ascii=False).encode
    def encode(v, field=None):
        if field in QUANTITIES:
            if isinstance(v, Decimal):
                check(v.is_finite() and v >= 0, 'invalid quantity')
            else:
                v = quantity(v)
        if field and field.endswith('_ms'):
            check(type(v) is int and v >= 0, 'time must be nonnegative integer milliseconds')
        if v is None: return 'null'
        if type(v) is bool: return 'true' if v else 'false'
        if type(v) is int: return str(v)
        if isinstance(v, Decimal):
            check(v.is_finite(), 'nonfinite number')
            return decimal_text(v)
        check(type(v) is not float, 'binary floats are not canonical capacity quantities')
        if isinstance(v, str): return encode_string(v)
        if isinstance(v, dict):
            check(all(isinstance(k, str) for k in v), 'JSON object keys must be strings')
            return '{' + ','.join(encode_string(k) + ':' + encode(v[k], k)
                                   for k in sorted(v)) + '}'
        check(isinstance(v, list), 'unsupported canonical value')
        if field in UNORDERED:
            keys = UNORDERED[field]
            identities = [tuple(x[k] for k in keys) for x in v]
            check(len(identities) == len(set(identities)), 'duplicate unordered identity')
            v = sorted(v, key=lambda x: tuple(x[k] for k in keys))
        elif field in SETS:
            check(all(isinstance(x, str) for x in v) and len(v) == len(set(v)), 'invalid set list')
            v = sorted(v)
        return '[' + ','.join(encode(x) for x in v) + ']'
    return encode(value).encode('utf-8')


def digest(kind, payload):
    check(isinstance(kind, str) and kind, 'hash payload type required')
    return hashlib.sha256(canonical_bytes(dict(canonical_version=VERSION, payload_type=kind,
                                              payload=payload))).hexdigest()
