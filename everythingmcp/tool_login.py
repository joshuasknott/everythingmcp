"""Short-lived sign-in offers belonging to one unlocked local Hitch instance."""
import threading
import time

from . import registry, tool_oauth, tool_sources
from .tool_sources import ToolError

OPERATIONS = {'inspect_tool_login','start_tool_login','tool_login_status','cancel_tool_login'}
EXPIRED = 'This sign-in expired or was already used. Start again from Tools.'


class ToolLogin:
    def __init__(self,runtime):
        self.runtime = runtime
        self.lock = threading.Lock()
        self.pending = {}

    def manage(self, operation, data):
        if self.runtime.store.demo or not self.runtime.enabled:
            raise ToolError('Tool sign-in is available in a live local session.')
        if operation == 'inspect_tool_login':
            label = registry.check_label(data['label'])
            config = tool_sources.validate_config(data['config'])
            if config['kind'] != 'http' or config.get('token'):
                raise ToolError('Choose an HTTP server without a supplied token.')
            with self.runtime.store.db() as db:
                if db.execute("SELECT 1 FROM hitch_connections WHERE role='source' AND label=?",(label,)).fetchone():
                    raise ToolError('Choose a new connection name.')
            meta = tool_oauth.discover(config['url'], self.runtime.origin+tool_oauth.CALLBACK,
                                       data.get('client_id',''),data.get('scopes',''),data.get('confidential') is True,
                                       modern=config.get('modern', False))
            key = registry.key()
            with self.lock:
                now = time.monotonic()
                self.pending = {k:v for k,v in self.pending.items() if v['until']>now}
                if len(self.pending) >= 32:
                    raise ToolError('Finish another tool sign-in first, or wait ten minutes.')
                self.pending[key] = dict(label=label,config=config,meta=meta,stage='review',until=now+600)
            return dict(meta,id=key)
        key = data['id']
        with self.lock:
            item = self.pending.get(key)
            if not item or item['until'] <= time.monotonic():
                self.pending.pop(key,None)
                raise ToolError(EXPIRED)
            stage = item['stage']
            if operation in ('tool_login_status','cancel_tool_login'):
                if stage == 'done':
                    self.pending.pop(key,None)
                    return item['result']
                if stage == 'finishing':
                    return dict(done=False,finishing=True)
                if operation == 'cancel_tool_login':
                    self.pending.pop(key,None)
                    return dict(done=True,cancelled=True)
                return dict(done=False)
            if operation != 'start_tool_login' or stage != 'review':
                raise ToolError(EXPIRED)
            item['stage'] = 'starting'
        try:
            meta = item['meta']
            state, verifier, bound, target = tool_oauth.begin(meta,item['config']['url'],data.get('secret',''))
            with self.lock:
                if key not in self.pending:
                    raise ToolError(EXPIRED)
                item.update(stage='waiting',state=state,verifier=verifier,meta=bound)
            return dict(url=target)
        except Exception:
            with self.lock:
                self.pending.pop(key,None)
            raise

    def finish(self,query):
        if self.runtime.store.demo or not self.runtime.enabled or self.runtime.closed.is_set():
            raise ToolError(EXPIRED)
        state = query.get('state')
        with self.lock:
            item = next((v for v in self.pending.values() if v['stage']=='waiting' and v['state']==state),None)
            if not item or item['until'] <= time.monotonic():
                raise ToolError(EXPIRED)
            item['stage'] = 'finishing'
        result = dict(done=True,ok=False,message='Sign-in failed. Start again from Tools.')
        try:
            meta = item['meta']
            if any(len(query.getlist(name))>1 for name in ('state','iss','error','code')):
                raise ToolError('Unexpected sign-in parameters.')
            if (meta['requires_iss'] or 'iss' in query) and query.get('iss') != meta['issuer']:
                raise ToolError('The provider did not confirm its identity. No connection was saved.')
            if 'error' in query:
                raise ToolError('Sign-in was cancelled or denied. No connection was saved.')
            code = query.get('code','')
            if not 1 <= len(code) <= 8192:
                raise ToolError('Missing authorization code.')
            config = item['config']
            token,oauth = tool_oauth.exchange(meta,config['url'],dict(grant_type='authorization_code',
                              code=code,code_verifier=item['verifier'],redirect_uri=meta['redirect']))
            config = dict(config,token=token,oauth=oauth)
            public = tool_sources.discover(config)
            if self.runtime.closed.is_set():
                raise ToolError(EXPIRED)
            registry.install(self.runtime.store,'source',item['label'],config,public)
            result.update(ok=True,count=len(public['tools']),message='Connected. Return to Tools to choose app access.')
        except ToolError as exc:
            result.update(message=str(exc))
        except Exception:
            # Never forward an upstream response, URL, code or credential.
            pass
        finally:
            with self.lock:
                item.clear()
                item.update(stage='done',until=time.monotonic()+120,result=result)
        return result


def manager(runtime):
    with runtime.lock:
        if not hasattr(runtime,'tool_login'):
            runtime.tool_login = ToolLogin(runtime)
        return runtime.tool_login
