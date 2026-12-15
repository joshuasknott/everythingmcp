"""Compile a bounded OpenAPI 3 subset without network access or generated code."""
from copy import deepcopy
import hashlib
import re

from .registry import encode
from .spec_input import document
from .tool_sources import descriptor

_METHODS = ('get','post','put','patch','delete')
_NAME = r'[A-Za-z_][a-zA-Z0-9_.-]{0,99}'
_PATH_FIELD = re.compile(r'\{(' + _NAME + r')\}')
_PRIMITIVES = ('string','integer','number','boolean')
_RESERVED = {'__proto__','constructor','prototype'}
_UNSAFE = re.compile(r'(?i)(^|[-_.])(access[-_]?token|api[-_]?key|authorization|token|password|client_secret)([-_.]|$)')


def _object(data):
    if not isinstance(data,dict):
        raise ValueError('Expected an object')
    return data


def _list(data):
    if not isinstance(data,list):
        raise ValueError('Expected a list')
    return data


def _short(value, length=220):
    if not isinstance(value,str):
        return ''
    return ' '.join(value.split())[:length]


def _resolve(root, data):
    seen = set()
    data = _object(data)
    while '$ref' in data:
        ref = data['$ref']
        if (not isinstance(ref,str) or not ref.startswith('#/components/') or '%' in ref or ref in seen
                or len(seen) >= 10 or any(k not in ('$ref','description','summary') for k in data)):
            raise ValueError('Only simple local component references are supported')
        seen.add(ref)
        data = root
        for piece in ref[2:].split('/'):
            part = piece.replace('~1','/').replace('~0','~')
            if part in _RESERVED or part not in data:
                raise ValueError('Missing local component')
            data = _object(data[part])
    return data


def _schema(root, spec, remaining, depth=0):
    remaining[0] -= 1
    if depth>10 or remaining[0]<0:
        raise ValueError('Input schema is recursive or too large')
    spec = _resolve(root,spec)
    if set(spec) & {'allOf','anyOf','not','oneOf','patternProperties','if','then','else','contains','prefixItems',
                    'contentEncoding','contentMediaType','dependentSchemas','unevaluatedProperties','discriminator'}:
        raise ValueError('Composite or binary schemas require manual setup')
    kind = spec.get('type','object' if 'properties' in spec else 'string')
    if kind not in (*_PRIMITIVES,'object','array') or spec.get('format') in ('binary','byte','password'):
        raise ValueError('Choose ordinary JSON values')
    out = {'type':kind}
    if 'description' in spec:
        out['description'] = _short(spec['description'],512)
    if 'enum' in spec:
        options = _list(spec['enum'])
        if not options or len(options)>100 or len(encode(options))>4096 or any(isinstance(v,(list,dict)) for v in options):
            raise ValueError('Unsupported enumeration')
        out['enum'] = options
    # Never compile untrusted regular expressions or expose private examples.
    for key in ('minimum','maximum','minLength','maxLength','minItems','maxItems','uniqueItems'):
        if key in spec:
            out[key] = spec[key]
    if kind=='object':
        properties = {}
        for name,child in _object(spec.get('properties',{})).items():
            if _resolve(root,child).get('readOnly') is True:
                continue
            if not re.fullmatch(_NAME,name) or name in _RESERVED or _UNSAFE.search(name):
                raise ValueError('Check input names and put credentials in the sign-in settings')
            properties[name] = _schema(root,child,remaining,depth+1)
        required = _list(spec.get('required',[]))
        if not all(isinstance(k,str) for k in required):
            raise ValueError('Invalid required properties')
        if set(required)-set(properties)-set(spec.get('properties',{})):
            raise ValueError('Unknown required property')
        out.update(properties=properties, required=[n for n in required if n in properties],
                   additionalProperties=False if properties else spec.get('additionalProperties') is True)
        if not properties and not out['additionalProperties']:
            raise ValueError('Choose a JSON object with named fields or explicit free-form values')
    if kind=='array':
        out['items'] = _schema(root,spec.get('items',{}),remaining,depth+1)
    if len(encode(out))>32_768:
        raise ValueError('Input schema is too large')
    return out


def _auth(root, operation):
    requirements = _list(operation.get('security',root.get('security',[])))
    choices = []
    schemes = _object(_object(root.get('components',{})).get('securitySchemes',{}))
    for clause in requirements:
        if not _object(clause):
            choices.append({'type':'none'})
        elif len(clause)==1:
            scheme = _resolve(root,schemes.get(next(iter(clause))))
            kind = scheme.get('type')
            if kind=='http' and scheme.get('scheme','').lower() in ('basic','bearer'):
                choices.append(dict(type=scheme['scheme'].lower()))
            elif kind in ('oauth2','openIdConnect'):
                choices.append(dict(type='bearer'))
            elif kind=='apiKey' and scheme.get('in') in ('header','query') and isinstance(scheme.get('name'),str):
                choices.append(dict(type=scheme['in'],name=scheme['name']))
    if requirements and not choices:
        raise ValueError('This endpoint needs a different authentication scheme')
    return choices


def _operation(root, path, group, method, spec):
    if ('servers' in group or 'servers' in spec or spec.get('callbacks') or '$ref' in group):
        raise ValueError('Per-operation servers or callbacks require manual setup')
    if (not re.fullmatch(r'/[0-9a-zA-Z~@_./{}:-]{0,1023}',path) or '//' in path
            or any(part in ('.','..') for part in path.split('/')) or
            any(c in _PATH_FIELD.sub('',path) for c in '{}')):
        raise ValueError('Use a fixed API path with simple path parameters')
    variables = set(_PATH_FIELD.findall(path))
    params = {}
    for parent in (group,spec):
        for src in _list(parent.get('parameters', [])):
            src = _resolve(root,src)
            name = src.get('name')
            if (not isinstance(name,str) or not re.fullmatch(_NAME,name) or name in _RESERVED or
                    _UNSAFE.search(name) or name=='body'):
                raise ValueError('Use plain parameter names and separate credentials')
            where = src.get('in')
            if where not in ('path','query') or ('style' in src and src['style'] != ('simple' if where=='path' else 'form')):
                raise ValueError('Only path and query fields are supported')
            if name in params and params[name]['in']!=where:
                raise ValueError('Duplicate parameter name in different locations')
            params[name]=src
    if {n for n,p in params.items() if p['in']=='path'}!=variables or len(params)>48:
        raise ValueError('Check the number and names of path and query fields')
    props, required, remaining = {}, [], [250]
    for name,p in params.items():
        schema=_schema(root,p.get('schema',{}),remaining)
        if schema['type'] not in _PRIMITIVES:
            raise ValueError('Use single values for path and query fields')
        if p.get('description'):
            schema['description']=_short(p['description'],512)
        props[name]=schema
        if p.get('required') is True or name in variables:
            required.append(name)
    if 'requestBody' in spec:
        if method=='get':
            raise ValueError('GET requests with a body are unsupported')
        body=_resolve(root,spec['requestBody'])
        media=_object(body.get('content',{})).get('application/json')
        if not isinstance(media,dict) or 'schema' not in media:
            raise ValueError('Only application/json request bodies are supported')
        props['body']=_schema(root,media['schema'],remaining)
        if body.get('required') is True:
            required.append('body')
    name=spec.get('operationId') or re.sub('[^a-zA-Z0-9_]+','_',method+path).strip('_')[:96]
    if not isinstance(name,str) or not re.fullmatch(_NAME,name) or name in _RESERVED:
        raise ValueError('Use a short operation ID with letters, digits, underscores, dots or hyphens')
    summary=_short(spec.get('summary') or spec.get('description') or name)
    schema=dict(type='object',properties=props,required=required,additionalProperties=False)
    return dict(method=method.upper(),path=path,name=name,summary=summary,schema=schema,auth=_auth(root,spec))


def analyze(text):
    root=document(text)
    version=root.get('openapi','')
    if not isinstance(version,str) or not re.fullmatch(r'3\.[012]\.\d+',version):
        raise ValueError('Choose an OpenAPI 3 document in JSON or YAML.')
    paths=_object(root.get('paths'))
    if len(paths)>1000:
        raise ValueError('Choose a document with at most 1,000 paths.')
    offered, rejected, known = [], [], set()
    for path,group in paths.items():
        if not isinstance(group,dict):
            raise ValueError('Each path must be an object.')
        for method in _METHODS:
            if method not in group:
                continue
            try:
                rule=_operation(root,path,group,method,_object(group[method]))
                if rule['name'] in known:
                    raise ValueError('Duplicate operation ID')
                describe(rule)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError) as exc:
                reason=str(exc) if type(exc) is ValueError else 'Unsupported structure or schema'
                rejected.append(dict(operation=method.upper()+' '+_short(path,180),reason=reason[:170]))
            else:
                offered.append(rule)
                known.add(rule['name'])
            if len(rejected)+len(offered)>1000:
                raise ValueError('Select at most 1,000 operations per document.')
    if not offered:
        raise ValueError('No supported operations. ' + (rejected[0]['reason'] if rejected else 'Use a GET, POST, PUT, PATCH or DELETE path.'))
    servers=[s['url'] for s in _list(root.get('servers',[])) if isinstance(s,dict) and isinstance(s.get('url'),str)]
    return dict(title=_short(_object(root.get('info',{})).get('title'),80) or 'Custom API',
                digest=hashlib.sha256(text.encode()).hexdigest(), servers=servers[:20], operations=offered, skipped=rejected)


def describe(rule):
    message = rule['method']+' '+rule['path']+' · '+rule['summary']
    if rule['method']!='GET':
        message+=' · Requires owner approval every time.'
    spec = descriptor(rule['name'],message,deepcopy(rule['schema']),extra=[rule['method'],rule['path']])
    return dict(spec,requires_review=rule['method']!='GET',read_only=rule['method']=='GET')
