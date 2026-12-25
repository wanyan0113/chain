"""Primary registry structural checks.  Only the reviewed local rule is eligible."""
import hashlib
import json
import math
from importlib.metadata import version

from jsonschema import Draft202012Validator


# Reviewed baseline blob with only CRLF changed to LF. Never derive this from a Run.
PRIMARY_SHA256 = "21c1dba9e479046a1af21fcc964cd4f045957a3a9228bdedf79fbd1dd133daeb"
SUPPORTED = {"jsonschema": "4.26.0", "referencing": "0.37.0",
             "jsonschema-specifications": "2025.9.1"}


def plain(value):
    kind = type(value)
    if kind is dict:
        return all(type(k) is str and plain(v) for k, v in value.items())
    if kind is list:
        return all(plain(item) for item in value)
    if kind is float:
        return math.isfinite(value)
    return kind in (int, bool, str, type(None))


def registry_errors(path, registry, *, primary):
    from .registry_policy import active_mode, record
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="strict")
    schema = json.loads(text)
    identity = hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()
    route = "legacy-mode"
    if active_mode() == "development":
        route = "development"
    elif primary and path.name == "team_evaluation.primary.schema.json":
        route = "unapproved-rule"
        if identity == PRIMARY_SHA256:
            try:
                if any(version(k) != v for k, v in SUPPORTED.items()):
                    route = "dependency"
                elif not plain(registry):
                    route = "special-input"
                elif build(schema)(registry):
                    record(path, raw, identity, "full-primary", "eligible")
                    return []
                else:
                    route = "diagnostic"
            except Exception:
                route = "probe-exception"
    # Full fallback errors and exceptions propagate to the original caller.
    record(path, raw, identity, "legacy", route)
    errors = list(Draft202012Validator(schema).iter_errors(registry))
    if route == "probe-exception" and not errors:
        raise ValueError("primary validation aborted despite successful diagnostic fallback")
    return errors


def build(doc):
    seen = {}

    def compile_node(node):
        if not isinstance(node, dict):
            raise ValueError
        if '$ref' in node:
            ref = node['$ref']
            if set(node) != {'$ref'} or not ref.startswith('#/$defs/') or ref.count('/') != 2:
                raise ValueError
            if ref not in seen:
                seen[ref] = compile_node(doc['$defs'][ref.split('/')[-1]])
            return seen[ref]
        if set(node) - {'$schema', '$defs', 'type', 'additionalProperties', 'properties', 'required', 'items', 'minItems', 'maxItems', 'uniqueItems', 'minimum', 'maximum', 'minLength', 'const', 'enum'}:
            raise ValueError
        if 'const' in node and len(node) == 1 and isinstance(node['const'], str):
            literal = node['const']
            return lambda v: type(v) is str and v == literal
        if 'enum' in node and len(node) == 1 and all((type(k) == str for k in node['enum'])):
            values = frozenset(node['enum'])
            return lambda v: type(v) is str and v in values
        typ = node['type']
        nullable = isinstance(typ, list) and 'null' in typ
        if nullable:
            if len(typ) != 2:
                raise ValueError
            typ = next((k for k in typ if k != 'null'))
            original = compile_node(dict(node, type=typ))
            return lambda v: v is None or original(v)

        def exact(keys):
            if set(node) - set(keys.split()) - {'type', '$defs', '$schema'}:
                raise ValueError
        if typ == 'object':
            exact('properties required additionalProperties')
            children = {k: compile_node(v) for k, v in node.get('properties', {}).items()}
            required = frozenset(node.get('required', []))
            extra = node['additionalProperties']
            if extra is False:

                def obj(v):
                    if type(v) != dict or not required <= v.keys() or (not v.keys() <= children.keys()):
                        return False
                    for k, item in v.items():
                        if not children[k](item):
                            return False
                    return True
                return obj
            if children or required:
                raise ValueError
            handle = compile_node(extra)

            def mapping(v):
                if type(v) != dict:
                    return False
                for k, item in v.items():
                    if type(k) != str or not handle(item):
                        return False
                return True
            return mapping
        if nullable:
            raise ValueError
        if typ == 'array':
            exact('items uniqueItems minItems maxItems')
            item = compile_node(node['items'])
            unique = node.get('uniqueItems', False)
            minimum = node.get('minItems', 0)
            maximum = node.get('maxItems', float('inf'))
            if unique and node['items']['type'] != 'string':
                raise ValueError

            def seq(v):
                if type(v) != list or not minimum <= len(v) <= maximum:
                    return False
                for x in v:
                    if not item(x):
                        return False
                return not unique or len(set(v)) == len(v)
            return seq
        if typ == 'string':
            exact('minLength')
            n = node.get('minLength', 0)
            return lambda v: type(v) == str and len(v) >= n
        if typ == 'number':
            exact('minimum maximum')
            lo = node.get('minimum', -math.inf)
            hi = node.get('maximum', math.inf)
            return lambda v: type(v) in (int, float) and lo <= v <= hi
        raise ValueError
    return compile_node(doc)
