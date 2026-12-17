"""A small JSON Schema check for tool arguments: the subset the catalogue uses (object, string, number, integer,
boolean, array of strings, a type or null, enum, required, no extra keys). Returns problems; an empty list is valid."""

TYPES = {'string': str, 'number': (int, float), 'integer': int, 'boolean': bool, 'array': list, 'object': dict}


def problems(schema, args):
    if not isinstance(args, dict):
        return ['arguments: expected an object']
    out = []
    props = schema.get('properties', {})
    out += [f'{k}: required' for k in schema.get('required', []) if args.get(k) in (None, '')]
    for k, v in args.items():
        spec = props.get(k)
        if spec is None:
            if schema.get('additionalProperties') is False:
                out.append(f"{k}: not an argument of this tool (it takes {', '.join(props) or 'none'})")
            continue
        t = spec.get('type')
        if isinstance(t, list):   # a type, or null to clear the field
            t = next(x for x in t if x != 'null')
        if v is None or t is None or v == '' and t != 'string':   # t None: several kinds, which the operation checks
            continue
        ok = isinstance(v, TYPES[t]) and not (t in ('number', 'integer') and isinstance(v, bool))
        if t == 'integer' and isinstance(v, float) and v.is_integer():
            ok = True
        if not ok:
            out.append(f'{k}: expected {t}, got {type(v).__name__}')
            continue
        if 'enum' in spec and v not in spec['enum']:
            out.append(f"{k}: one of {', '.join(map(str, spec['enum']))}, got {v!r}")
        if t == 'array':
            item = (spec.get('items') or {})
            for x in v:
                if 'enum' in item and x not in item['enum']:
                    out.append(f"{k}: items are {', '.join(item['enum'])}, got {x!r}")
        if t in ('number', 'integer') and 'minimum' in spec and v < spec['minimum']:
            out.append(f"{k}: at least {spec['minimum']}")
    return out
