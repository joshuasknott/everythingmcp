"""Declarative REST endpoints, webhooks and reviewed OpenAPI operations."""
import asyncio
import base64
from contextlib import aclosing
import json
import re
from urllib.parse import quote, quote_plus, urlsplit

import httpx

from . import openapi, registry
from .agents.endpoints import public_url
from .agents.network import PublicTransport
from .agents.profiles import AgentError
from .tool_sources import ToolError, _check_secrets

OPERATIONS = {'api_load','api_review','api_install','webhook_install'}
_FORBID = {'connection','cookie','host','content-type','content-length','transfer-encoding','user-agent',
           'accept-encoding','accept','proxy-authorization','forwarded','trailer','via','upgrade','expect',
           'te','x-http-method-override','x-method-override','x-http-method','x-original-url','x-rewrite-url'}


def endpoint(url, origin, *, local=True):
    if not isinstance(url,str):
        raise ValueError('Choose a server address.')
    if local and re.fullmatch(r'http://127\.0\.0\.1:[1-9]\d{0,4}(?:/[-\w.~]+)*/?',url,re.ASCII):
        parsed = urlsplit(url)
        if (parsed.port == urlsplit(origin).port or parsed.port < 1024 or
                any(piece in ('.','..') for piece in parsed.path.split('/'))):
            raise ValueError('Choose a loopback API port above 1023, separate from Hitch.')
        return url.rstrip('/')
    return public_url(url).rstrip('/')


def _auth(data):
    auth = data.get('auth') or {'type':'none'}
    if not isinstance(auth,dict) or not auth.keys()<={'type','name','token'}:
        raise ValueError('Choose an authorization method for this API.')
    kind = auth.get('type')
    if kind not in ('none','basic','bearer','header','query','telegram'):
        raise ValueError('Unsupported API authorization method.')
    key = auth.get('name','')
    token = auth.get('token','')
    if kind in ('header','query'):
        if (not isinstance(key,str) or not re.fullmatch('[a-zA-Z][a-zA-Z0-9_.-]{0,79}',key)
                or key.lower() in _FORBID or key.lower().startswith(('proxy-','sec-','x-forwarded-','access-control-'))):
            raise ValueError('Choose a dedicated API key name.')
    elif key:
        raise ValueError('A key name is only used with header or query authentication.')
    if kind=='none':
        if token:
            raise ValueError('Choose an authentication method before entering a key.')
    elif (not isinstance(token,str) or not re.fullmatch(r'[!-~]{1,8192}',token)
          or token.startswith(('emcp_', 'hbridge_', 'hitch_'))):
        raise ValueError('Use separate credentials for this service.')
    if kind=='basic' and (not token.partition(':')[2] or not token.partition(':')[0]):
        raise ValueError('Use a username and key separated by a colon.')
    if kind=='telegram' and not re.fullmatch(r'[0-9]+:[a-zA-Z0-9_-]{16,128}',token):
        raise ValueError('Enter your Telegram bot credential.')
    return dict(type=kind,**({'name':key} if key else {})),token


def describe(config):
    if config['kind']=='webhook':
        return [dict(openapi.describe(dict(method='POST',path='(private webhook)',name='send_webhook',
                    summary='Send reviewed JSON to ' + urlsplit(config['base']).hostname,
                    schema={'type':'object','properties':{'body':{'type':'object'}},'required':['body'],
                            'additionalProperties':False})),requires_review=True)]
    return [openapi.describe(op) for op in config['operations']]


def _operation(config, tool):
    for op in config.get('operations',[]):
        if op['name']==tool['name'] and openapi.describe(op)['signature']==tool['signature']:
            return op
    raise ToolError('This API definition changed. Review the connection again.')


def _scalar(value):
    return str(value).lower() if isinstance(value,bool) else str(value)


def _build(config,tool,args):
    base, headers, params = config['base'], {}, {}
    auth, token = config['auth'], config['token']
    if config['kind']=='webhook':
        if tool['signature']!=describe(config)[0]['signature']:
            raise ToolError('The webhook definition changed.')
        path,method = '', 'POST'
    else:
        op = _operation(config,tool)
        variables = set(openapi._PATH_FIELD.findall(op['path']))
        def part(found):
            value = _scalar(args[found[1]])
            if (not value or len(value)>1024 or value in ('.','..') or not value.isprintable() or
                    any(mark in value for mark in ('/','\\','%','?','#',';'))):
                raise ToolError('Use a single identifier per path field.')
            return quote(value, safe='')
        path = openapi._PATH_FIELD.sub(part,op['path'])
        if any(piece in ('.','..') for piece in path.split('/')):
            raise ToolError('Invalid API path')
        method = op['method']
        params = {key:_scalar(value) for key,value in args.items() if key not in variables and key!='body'}
    if auth['type']=='bearer':
        headers['Authorization']='Bearer '+token
    elif auth['type']=='basic':
        headers['Authorization']='Basic '+base64.b64encode(token.encode()).decode('ascii')
    elif auth['type']=='header':
        headers[auth['name']]=token
    elif auth['type']=='query':
        params[auth['name']]=token
    elif auth['type']=='telegram':
        if base!='https://api.telegram.org' or path not in ('/getChat','/getMe','/getChatMemberCount') or method!='GET':
            raise ToolError('Unsupported Telegram method.')
        path='/bot'+token+path
    url=base+path
    if len(url)>8192 or len(registry.encode(params))>16_384:
        raise ToolError('Shorten the API request.')
    return method,url,params,headers,args.get('body')


async def _send(method,url,params,headers,body,*,limit,timeout):
    remote = url.startswith('https://')
    # Webhook paths, query keys and bot addresses can contain credentials.
    # The high-level client logs complete URLs at INFO. One fresh transport
    # avoids that logger, cookies and redirects. Never reuse a connection.
    request=httpx.Request(method,url,params=params,headers={
            'Accept':'application/json, text/plain, application/yaml, text/yaml',
            'Accept-Encoding':'identity','User-Agent':'Hitch', **headers},json=body,
            extensions={'timeout':httpx.Timeout(timeout,connect=min(timeout,8)).as_dict()})
    transport=PublicTransport(url) if remote else httpx.AsyncHTTPTransport(trust_env=False,retries=0)
    async with transport:
        async with aclosing(await transport.handle_async_request(request)) as response:
            if not 200<=response.status_code<300:
                if 300<=response.status_code<400:
                    raise ToolError('API redirected the request. Review the final URL separately.')
                if response.status_code in (401,403):
                    raise ToolError('The API refused access. Check authentication and scopes.')
                raise ToolError('API returned HTTP '+str(response.status_code)+'. Check the original service before retrying.')
            raw=bytearray()
            async for chunk in response.aiter_raw(65536):
                raw.extend(chunk)
                if len(raw)>limit:
                    raise ToolError('API response exceeds the size limit. Narrow the request.')
            return response.status_code,raw.decode('utf-8-sig')


async def _bounded(request,cancel,timeout,limit):
    work=asyncio.create_task(_send(*request,timeout=timeout,limit=limit))
    try:
        async with asyncio.timeout(timeout):
            while not work.done():
                if cancel and cancel.is_set():
                    raise ToolError('API request cancelled. Check the target before retrying.')
                await asyncio.wait([work],timeout=.08)
            return work.result()
    except ToolError:
        raise
    except (httpx.HTTPError, ValueError, OSError, AgentError, TimeoutError):
        raise ToolError('API unavailable or response unreadable. No automatic retry. Check the service before retrying.') from None
    finally:
        if not work.done():
            work.cancel()
            await asyncio.gather(work,return_exceptions=True)


def invoke(config,tool,args,emit,cancel):
    request=_build(config,tool,args)
    emit('progress','Reviewed API operation verified')
    if cancel.is_set():
        raise ToolError('Request cancelled before dispatch')
    code,text=asyncio.run(_bounded(request,cancel,config['timeout'],240_000))
    token=config['token']
    secrets = [token,quote(token,safe=''),quote_plus(token),base64.b64encode(token.encode()).decode()]
    if config['auth']['type']=='basic':
        secrets.append(token.partition(':')[2])
    if config['kind']=='webhook':
        secrets.extend([config['base'],urlsplit(config['base']).path])
    result = {'status':code,'text':text or 'HTTP '+str(code)}
    if text:
        try:
            data=json.loads(text)
            if isinstance(data,(dict,list)):
                result.update(data=data,text=text[:3000])
        except (ValueError,RecursionError):
            pass
    try:
        content=registry.encode(result)
        if any(value and (value in text or registry.encode(value)[1:-1] in content) for value in secrets):
            raise ToolError('API returned private connection details. Result withheld.')
        content.encode('utf8')
    except (ValueError,RecursionError,UnicodeError) as exc:
        if isinstance(exc,ToolError):
            raise
        raise ToolError('Unsupported JSON response.') from None
    return result


def load_api(url, origin):
    source=endpoint(url, origin, local=False)
    status,text=asyncio.run(_bounded(('GET',source,{}, {}, None),None,15,700_000))
    return dict(document=text)


def _chosen(report, selection, auth):
    if not isinstance(selection,list) or not 1<=len(selection)<=64 or not all(isinstance(k,str) for k in selection):
        raise ValueError('Select between 1 and 64 operations.')
    chosen=[op for op in report['operations'] if op['name'] in selection]
    if len(chosen)!=len(selection):
        raise ValueError('The operation list changed. Review the document again.')
    for op in chosen:
        if op['auth'] and auth not in op['auth']:
            raise ValueError('The selected authentication method does not match '+op['name']+'. Use a separate connection.')
        if auth.get('type')=='query' and any(k.lower()==auth['name'].lower() for k in op['schema']['properties']):
            raise ValueError('An input conflicts with the API key name.')
        if 'body' in op['schema']['properties'] and op['method']=='GET':
            raise ValueError('GET requests must not include a body.')
    if len(registry.encode(chosen).encode())>512_000:
        raise ValueError('Choose fewer API operations.')
    return chosen


def manage(runtime,operation,data,admin):
    if not runtime.enabled or not runtime.store.local_extensions or data.get('confirm') is not True:
        raise ValueError('Review this API in local Hitch.')
    if operation=='api_load':
        return load_api(data['url'],runtime.origin)
    if operation=='api_review':
        return openapi.analyze(data.get('document'))
    base=endpoint(data.get('base'),runtime.origin)
    label=registry.check_label(data['label'])
    auth,token=_auth(data)
    if token and (token==admin or (auth['type']=='basic' and
            (token.partition(':')[2]==admin or token.partition(':')[2].startswith(('emcp_','hbridge_','hitch_'))))):
        raise ValueError('Do not use Hitch credentials for API authentication.')
    if admin and len(admin)>15 and admin in base or re.search(r'/(?:emcp_|hbridge_)[A-Za-z0-9_-]{12,}',base):
        raise ValueError('Choose a separate API target.')
    config=dict(base=base,auth=auth,token=token,timeout=30)
    if operation=='api_install':
        report=openapi.analyze(data['document'])
        if data.get('digest')!=report['digest']:
            raise ValueError('This document changed. Review the operations again.')
        chosen=_chosen(report,data['selected'],auth)
        if auth['type']=='telegram' and (base!='https://api.telegram.org' or
                any(op['path'] not in ('/getChat','/getMe','/getChatMemberCount') or op['method']!='GET' for op in chosen)):
            raise ValueError('Choose the fixed Telegram Bot API operations.')
        config.update(kind='openapi',operations=chosen)
    elif operation=='webhook_install':
        if auth['type'] not in ('none','bearer','header') or not urlsplit(base).path:
            raise ValueError('Choose the full webhook path with optional bearer or header authorization.')
        config.update(kind='webhook')
    else:
        raise ValueError('Unsupported API setup.')
    public=_check_secrets(config,dict(kind=config['kind'],tools=describe(config)))
    identity=registry.install(runtime.store,'source',label,config,public)
    return dict(id=identity,count=len(public['tools']))
