"""Durable, grant-scoped task execution independent of any management window."""
from contextlib import contextmanager
import json
from pathlib import Path
import secrets
import sys
import threading
import time
from urllib.parse import urlsplit

from . import agents, budgets, registry, requests, samples, tool_sources
from .registry import key, open_data, seal, encode
from .store import Denied, digest

BUSY = ('awaiting_approval', 'queued', 'running')
BUSY_SQL = "('awaiting_approval','queued','running')"
SUMMARY = ('id', 'kind', 'target', 'label', 'model', 'parent', 'state', 'created_at', 'updated_at', 'expires')
RETAIN = 86400
APPROVE_FOR = 900


@contextmanager
def service_lease(path):
    """Recovery must never mistake another running broker for a crashed one."""
    lease = Path(str(Path(path).resolve())+'.hitch-lock')
    with lease.open('a+b') as handle:
        try:
            if sys.platform == 'win32':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError('Another Hitch instance is using this database. Close it or use a separate database.') from exc
        yield


def summary(row):
    return {k:row[k] for k in SUMMARY}


def record(db, row, state):
    db.execute("INSERT INTO audit(grant_id,event,outcome) VALUES(?,?,?)",
               (row['grant_id'], row['kind'] + '_task', state))


def transition(db, row, state, output=None):
    db.execute("""UPDATE hitch_tasks SET state=?,output=?,updated_at=unixepoch(),
                  started_at=CASE WHEN ?='running' THEN unixepoch() ELSE started_at END WHERE id=?""",
               (state, output, state, row['id']))
    record(db, row, state)
    if row['kind'] == 'agent' and state not in BUSY:
        db.execute(f"""UPDATE hitch_tasks SET state='cancelled', updated_at=unixepoch()
                       WHERE parent=? AND state IN {BUSY_SQL}""", (row['id'],))


def find_task(db, task_id, grant_id=None):
    row = db.execute("""SELECT t.* FROM hitch_tasks t JOIN active_grants g ON t.grant_id=g.id
                        WHERE t.id=? AND t.expires>unixepoch()""", (task_id,)).fetchone()
    if not row or (grant_id is not None and row['grant_id'] != grant_id):
        raise Denied('Task unavailable to this app or expired')
    return row


def approval_deadline(row):
    return min(row['expires'], row['review_until'])


class Runtime:
    def __init__(self, store, origin):
        self.store, self.origin = store, origin
        url = urlsplit(origin)
        self.enabled = store.team_policy is None and url.scheme == 'http' and url.hostname == '127.0.0.1'
        store.local_extensions = self.enabled and not store.demo
        self.port = url.port
        self.lock = threading.RLock()
        self.tickets = {}
        self.turns = {}
        self.active = {}
        self.closed = threading.Event()
        self.guard = None

    def start(self):
        if not self.enabled:
            return
        # Queued work may already have left the process just before a crash.
        # Never redispatch automatically, even for a normally pre-approved app.
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            for row in db.execute("SELECT * FROM hitch_tasks WHERE state IN ('queued','running')").fetchall():
                transition(db, row, 'interrupted')
            db.execute("""UPDATE hitch_tasks SET state='cancelled' WHERE parent IS NOT NULL
                          AND state='awaiting_approval'""")
            db.execute("""UPDATE pending SET state='uncertain_or_failed' WHERE state='processing'""")
        self.guard = threading.Thread(target=self._monitor, daemon=True, name='Hitch access monitor')
        self.guard.start()

    def begin_shutdown(self):
        # A delegated tool request may be waiting for an owner decision in a
        # live /bridge HTTP handler. Signal workers *before* draining requests.
        self.closed.set()
        with self.lock:
            for event, _ in self.active.values():
                event.set()

    def close(self):
        self.begin_shutdown()
        if self.guard:
            self.guard.join(timeout=2)
        with self.lock:
            outstanding = list(self.active.items())
            self.tickets.clear()
        if outstanding:
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                for task_id, _ in outstanding:
                    row = db.execute("SELECT * FROM hitch_tasks WHERE id=?", (task_id,)).fetchone()
                    if row and row['state'] in BUSY:
                        transition(db, row, 'interrupted')
            deadline = time.monotonic()+5
            for _, (_, thread) in outstanding:
                if thread.is_alive():
                    thread.join(max(0, deadline-time.monotonic()))

    def _monitor(self):
        cycles = 0
        while not self.closed.wait(.25):
            cycles += 1
            with self.lock:
                active = {k:v[0] for k,v in self.active.items()}
            if not active and cycles % 20:
                continue
            try:
                with self.store.db() as db:
                    if active:
                        valid = {r[0] for r in db.execute("""SELECT t.id FROM hitch_tasks t JOIN active_grants g
                            ON t.grant_id=g.id WHERE t.state IN ('running','queued') AND t.expires>unixepoch()""")}
                        for i in active.keys()-valid:
                            active[i].set()
                    if cycles % 20 == 0:
                        db.execute("""UPDATE hitch_tasks SET state='expired',updated_at=unixepoch()
                                      WHERE state='awaiting_approval' AND review_until<=unixepoch()""")
                    if cycles % 240 == 0:
                        from . import events
                        events.purge(db)
                        db.execute("DELETE FROM hitch_usage WHERE started < unixepoch('now','start of month','-5 months')")
                        for table in ('hitch_tasks','hitch_previews','hitch_receipts','hitch_retired'):
                            db.execute(f"""DELETE FROM {table} WHERE expires<=unixepoch()
                                OR grant_id NOT IN (SELECT id FROM active_grants)""")
            except Exception:
                # If authority cannot be established, fail closed.
                for event in active.values():
                    event.set()

    def _details(self, row, *, owner=False):
        result = summary(row)
        data = open_data(self.store, 'task:'+row['id'], row['payload'])
        if row['kind'] == 'agent':
            result.update(provider=data['provider'], tools=data['tool_names'],
                          from_tasks=[h['id'] for h in data.get('handoffs', [])])
            if data.get('routing'):
                result['routing'] = data['routing']
            if owner and budgets.owner_estimate(data) is not None:
                result['estimate_usd'] = budgets.owner_estimate(data)
        if data.get('retry_of'):
            result['retry_of'] = data['retry_of']
        if row['state'] == 'awaiting_approval':
            result.update(expires=approval_deadline(row), approval_url=self.origin+'/#activity')
            if owner:
                if row['kind'] == 'agent':
                    # The exact final string, including prior results and excerpts.
                    result.update(prompt=requests.message(data), sources=data.get('sources', []))
                else:
                    result.update(arguments=data['arguments'])
                    if data.get('destination'):
                        result.update(destination=data['destination'],operation=data['operation'])
            else:
                result['next'] = ('Show approval_url and wait in this conversation using task_status with this id, '
                                  'through_review=true and wait_seconds=20. Never resubmit the request.')
        if row['output']:
            value = open_data(self.store, 'output:'+row['id'], row['output'])
            if row['state'] == 'failed':
                result['error'] = value['error']
            elif not owner:
                result['result'] = value
                result['model'] = value.get('model') or result['model']
        if not owner:
            if row['events']:
                result['progress'] = open_data(self.store, 'events:'+row['id'], row['events'])
            if data.get('sources'):
                result['sources'] = [{k:v for k,v in item.items() if k != 'excerpt'} for item in data['sources']]
            if row['state'] in ('interrupted', 'failed', 'cancelled'):
                result['notice'] = ('No automatic retry. An external operation already in flight may have completed. '
                                    'Check its state before starting again.')
        return result

    def owner_tasks(self):
        with self.store.db() as db:
            rows = db.execute(f"""SELECT t.*, g.name AS grant_name FROM hitch_tasks t JOIN active_grants g
                ON t.grant_id=g.id WHERE t.expires>unixepoch()
                ORDER BY t.state IN {BUSY_SQL} DESC, t.rowid DESC LIMIT 100""").fetchall()
        return [dict(self._details(row, owner=True), grant_name=row['grant_name'], grant_id=row['grant_id'])
                for row in rows]

    def tasks(self, grant):
        with self.store.db() as db:
            requests.permitted(db, grant)
            return [summary(r) for r in db.execute("""SELECT * FROM hitch_tasks WHERE grant_id=?
                    AND expires>unixepoch() ORDER BY rowid DESC LIMIT 50""", (grant['id'],))]

    def status(self, grant, task_id, wait=0, *, through_review=False):
        deadline = time.monotonic()+wait
        # Wait only through reviews the host already knows about. A new child
        # review must interrupt this call so the owner sees the next request.
        reviews = None
        while True:
            with self.store.db() as db:
                requests.permitted(db, grant)
                row = find_task(db, task_id, grant['id'])
                children = [summary(r) for r in db.execute("""SELECT * FROM hitch_tasks
                    WHERE parent=? AND grant_id=? ORDER BY rowid""", (task_id, grant['id']))]
                pending = {c['id'] for c in children if c['state']=='awaiting_approval'}
                if row['state']=='awaiting_approval':
                    pending.add(task_id)
                if reviews is None:
                    reviews = pending if through_review else set()
                if (self.closed.is_set() or row['state'] not in BUSY or time.monotonic() >= deadline
                        or pending - reviews):
                    result = self._details(row)
                    if children:
                        result['tool_calls'] = children
                        if any(c['state']=='awaiting_approval' for c in children):
                            result.update(approval_url=self.origin+'/#activity',
                                          next='Show approval_url for the tool. Wait on the parent id with through_review=true and wait_seconds=20.')
                    return result
            time.sleep(.12)

    def submit(self, grant, kind, args, *, parent=None, retry=None):
        if not self.enabled or self.closed.is_set():
            raise Denied('Delegation is unavailable on this service')
        task_id = key()
        request_key = digest(args['request_id']) if args.get('request_id') else None
        fingerprint = digest(encode([kind, args, parent, retry]))
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            access = requests.permitted(db, grant)
            if request_key:
                if db.execute('SELECT 1 FROM hitch_retired WHERE grant_id=? AND digest=? AND expires>unixepoch()',
                              (grant['id'],request_key)).fetchone():
                    raise ValueError('Previous request retired after an access change. Check its outcome before retrying.')
                existing = db.execute('SELECT * FROM hitch_tasks WHERE grant_id=? AND request_key=?',
                                      (grant['id'], request_key)).fetchone()
                if existing:
                    if existing['fingerprint'] != fingerprint:
                        raise ValueError('This request_id is in use. Check the original task.')
                    if existing['expires'] <= time.time():
                        raise ValueError('This request has expired')
                    return self._details(existing)
            review_until = int(time.time()) + APPROVE_FOR
            if parent:
                parent_row = self._parent(db, grant, parent, args['tool_id'])
                timeout = registry.catalog(db)[0][parent_row['target']]['timeout']
                review_until = min(review_until, parent_row['started_at'] + timeout)
            if retry:
                old = find_task(db, retry, grant['id'])
                if old['state'] not in ('interrupted', 'failed') or old['parent'] or args.get('confirm') is not True:
                    raise Denied('Only an explicitly confirmed failed or interrupted top-level task can restart')
                target, label, model = old['target'], old['label'], old['model']
                kind = old['kind']
                if target not in access.get(kind+'s', {}):
                    raise Denied('Task access was removed')
                payload = open_data(self.store, 'task:'+retry, old['payload'])
                payload['retry_of'] = retry
                if kind == 'agent':
                    agent = registry.catalog(db)[0][target]
                    payload['quote'] = budgets.quote(db, agent, requests.message(payload))
                permission = 'ask'
            elif kind == 'agent' and 'route' in args:
                target, label, model, payload, permission = requests.choose(self.store, db, grant, args)
            else:
                target, label, model, payload, permission = requests.prepare(self.store, db, grant, kind, args)
            count = db.execute(f"""SELECT COUNT(*) FROM hitch_tasks WHERE state IN {BUSY_SQL}
                                   AND grant_id=?""", (grant['id'],)).fetchone()[0]
            total = db.execute(f"SELECT COUNT(*) FROM hitch_tasks WHERE state IN {BUSY_SQL}").fetchone()[0]
            if count >= 12 or total >= 48:
                raise ValueError('Too many active tasks. Wait for a result or cancel a task.')
            state = 'awaiting_approval' if permission == 'ask' or args.get('review') else 'queued'
            expires = min(grant['ends_at'] or 2**62, int(time.time())+RETAIN)
            db.execute("""INSERT INTO hitch_tasks
                (id,grant_id,kind,target,label,model,parent,state,expires,request_key,fingerprint,payload,review_until)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (task_id, grant['id'], kind, target, label, model, parent, state, expires, request_key,
                 fingerprint, seal(self.store, 'task:'+task_id, payload), min(expires, review_until)))
            row = find_task(db, task_id, grant['id'])
            record(db, row, state)
        if state == 'queued':
            self._launch(task_id)
        return self._details(row)

    def decide(self, task_id, decision, grant=None):
        if decision not in ('approve','reject','cancel') or (grant and decision != 'cancel'):
            raise Denied('Only the owner may approve a request')
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = find_task(db, task_id, grant['id'] if grant else None)
            if grant:
                requests.permitted(db, grant)
            if row['state'] not in BUSY or (decision != 'cancel' and row['state'] != 'awaiting_approval'):
                raise ValueError('This request is no longer pending')
            if row['state'] == 'awaiting_approval' and time.time() >= approval_deadline(row):
                state = 'expired'
            else:
                state = dict(approve='queued', reject='rejected', cancel='cancelled')[decision]
            if row['parent'] and state == 'queued':
                self._parent(db, requests.current(db, row['grant_id']), row['parent'], row['target'])
            transition(db, row, state)
        if state == 'queued':
            self._launch(task_id)
        else:
            with self.lock:
                if task_id in self.active:
                    self.active[task_id][0].set()
        return dict(id=task_id, state=state)

    def _launch(self, task_id):
        with self.lock:
            if self.closed.is_set():
                return
            cancel = threading.Event()
            worker = threading.Thread(target=self._run, args=(task_id, cancel), daemon=True,
                                      name='Hitch worker')
            self.active[task_id] = (cancel, worker)
            worker.start()

    def _progress(self, task_id, kind, text):
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = find_task(db, task_id)
            if row['state'] != 'running':
                raise Denied('Task stopped')
            binding = 'events:'+task_id
            events = open_data(self.store, binding, row['events']) if row['events'] else []
            events.append(dict(at=int(time.time()), kind=kind, message=text[:500]))
            db.execute('UPDATE hitch_tasks SET events=?,updated_at=unixepoch() WHERE id=?',
                       (seal(self.store, binding, events[-40:]), task_id))

    def _run(self, task_id, cancel):
        try:
            with self.store.db() as db:
                db.execute('BEGIN IMMEDIATE')
                row = find_task(db, task_id)
                if row['state'] != 'queued' or cancel.is_set():
                    return
                grant = requests.current(db, row['grant_id'])
                access, target = grant['access'], row['target']
                if target not in access.get(row['kind']+'s', {}):
                    raise Denied('Task no longer authorized')
                data = open_data(self.store, 'task:'+task_id, row['payload'])
                if row['parent']:
                    self._parent(db, grant, row['parent'], target)
                source = data['source_id'] if row['kind']=='tool' else target
                config = registry.profile(self.store, db, source)
                if (config['kind'] == 'demo') != self.store.demo:
                    raise Denied('Connection unavailable in this mode')
                profiles, tools = registry.catalog(db)
                if row['kind'] == 'agent':
                    if any(i not in tools or tools[i].get('direct_only') for i in data['tools']):
                        raise Denied('Tool is unavailable for delegation')
                    policy = budgets.reserve(db, task_id, profiles[target], requests.message(data), data.get('quote'))
                transition(db, row, 'running')

            def emit(kind, detail):
                self._progress(task_id, kind, detail)

            emit('started', row['label'])
            if cancel.is_set():
                raise Denied('Cancelled')
            if row['kind'] == 'tool':
                if self.store.demo:
                    result = samples.tool(data['arguments'])
                else:
                    with self.lock:
                        turn = self.turns.get(row['parent'])
                    if row['parent'] and not turn:
                        raise Denied('Agent turn ended')
                    from .tool_oauth import prepare
                    config = prepare(self.store, source, config)
                    # Credential refresh may block long enough for a grant or
                    # parent task to disappear before the access monitor runs.
                    with self.store.db() as db:
                        db.execute('BEGIN')
                        current = find_task(db, task_id, grant['id'])
                        requests.permitted(db, grant)
                        if current['state'] != 'running':
                            raise Denied('Task stopped')
                        if current['parent']:
                            self._parent(db, grant, current['parent'], target)
                    if cancel.is_set() or self.closed.is_set():
                        raise Denied('Cancelled')
                    result = tool_sources.invoke(config, tools[target], data['arguments'], emit=emit, cancel=cancel, turn=turn)
            elif self.store.demo:
                result = self._demo(grant, task_id, data, config, cancel)
            else:
                with self._bridge(grant, task_id, data['tools'], tools, cancel) as servers:
                    result = agents.run_agent(dict(config, model=row['model']), requests.message(data),
                                              emit=emit, cancel=cancel, mcp_servers=servers)
            if len(encode(result).encode()) > 600_000:
                raise tool_sources.ToolError('Result too large. Narrow the request.')
            self._finish(task_id, 'completed', result, cancel, policy if row['kind']=='agent' else None)
        except (Denied, agents.AgentCancelled):
            self._finish(task_id, 'cancelled', None, cancel)
        except (agents.AgentError, tool_sources.ToolError, budgets.Limit) as exc:
            self._finish(task_id, 'failed', {'error':str(exc)[:500]}, cancel)
        except Exception:
            self._finish(task_id, 'failed', {'error':'Connection failed. Check its settings, sign-in and availability.'}, cancel)
        finally:
            with self.lock:
                self.active.pop(task_id, None)

    def _finish(self, task_id, state, data, cancel, policy=None):
        with self.store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if policy is not None:
                budgets.settle(db, task_id, policy, data)
            try:
                row = find_task(db, task_id)
            except Denied:
                return
            if row['state'] not in ('queued', 'running'):
                return
            if self.closed.is_set() or cancel.is_set():
                state, data = ('interrupted' if self.closed.is_set() else 'cancelled'), None
            output = seal(self.store, 'output:'+task_id, data) if data is not None else None
            transition(db, row, state, output)

    def _parent(self, db, grant, parent, tool_id):
        row = find_task(db, parent, grant['id'])
        if row['kind'] != 'agent' or row['state'] != 'running':
            raise Denied('Parent task is no longer active')
        permitted = grant['access']['agent_tools'].get(row['target'], [])
        payload = open_data(self.store, 'task:'+parent, row['payload'])
        if tool_id not in permitted or tool_id not in payload['tools']:
            raise Denied('This tool was not delegated for this task')
        return row

    @contextmanager
    def _bridge(self, grant, parent, ids, tools, cancel):
        if not ids:
            yield []
            return
        ticket = 'hbridge_' + secrets.token_urlsafe(32)
        exposed = {}
        for i in ids:
            spec = tools[i]
            if spec.get('direct_only'):
                raise Denied('Tool is unavailable for delegation')
            name = spec['name']
            if name in exposed:
                name = name[:104] + '_' + i[:16]
            if name in exposed:
                raise Denied('Choose tools with distinct names')
            exposed[name] = spec
        if getattr(sys, 'frozen', False):
            cmd = str(Path(sys.executable).with_name('HitchBridge' + ('.exe' if sys.platform=='win32' else '')))
            args = []
        else:
            cmd, args = sys.executable, ['-I', str(Path(__file__).with_name('bridge.py').resolve())]
        server = dict(name='hitch', command=cmd, args=args,
                      env=[dict(name='HITCH_BRIDGE_PORT', value=str(self.port)),
                           dict(name='HITCH_BRIDGE_TICKET', value=ticket)])
        turn = tool_sources.Turn(cancel)
        with self.lock:
            self.tickets[ticket] = (grant, parent, exposed, cancel)
            self.turns[parent] = turn
        try:
            yield [server]
        finally:
            with self.lock:
                self.tickets.pop(ticket, None)
                self.turns.pop(parent, None)
            turn.close()

    def bridge(self, ticket, body):
        with self.lock:
            session = self.tickets.get(ticket)
        if not session or self.closed.is_set():
            raise Denied('Unknown task')
        grant, parent, exposed, cancel = session
        if cancel.is_set():
            raise Denied('Task ended')
        with self.store.db() as db:
            requests.permitted(db, grant)
            for tool in exposed.values():
                self._parent(db, grant, parent, tool['id'])
        if body['method'] == 'ping':
            return {}
        if body['method'] == 'tools/list':
            return dict(tools=[dict(name=name, description=tool['description'], inputSchema=tool['input_schema'])
                               for name,tool in exposed.items()])
        if body['method'] != 'tools/call' or body['params']['name'] not in exposed:
            raise Denied('Unknown delegated tool')
        try:
            spec = exposed[body['params']['name']]
            result = self._child(grant, parent, spec['id'], body['params'].get('arguments', {}), cancel)
            if result['state'] != 'completed':
                raise ValueError()
            value = result['result']
            text = value['text'] if value.keys() == {'text'} else encode(value)
            return dict(content=[dict(type='text', text=text)], isError=False)
        except (Denied, ValueError):
            return dict(content=[dict(type='text', text='Tool request denied, cancelled or failed')], isError=True)

    def _child(self, grant, parent, tool_id, arguments, cancel):
        child = self.submit(grant, 'tool', dict(tool_id=tool_id, arguments=arguments), parent=parent)
        self._progress(parent, 'tool', child['label']+' · '+child['state'])
        while child['state'] in BUSY:
            if self.closed.is_set() or cancel.wait(.15):
                raise Denied('Parent cancelled')
            child = self.status(grant, child['id'])
        self._progress(parent, 'tool', child['label']+' · '+child['state'])
        return child

    def _demo(self, grant, parent, payload, profile, cancel):
        self._progress(parent, 'progress', 'Preparing a simulated response')
        cancel.wait(.35)
        text = 'Simulation · ' + profile['answer']
        for tool_id in payload['tools']:
            child = self._child(grant, parent, tool_id, {}, cancel)
            if child['state'] != 'completed':
                raise tool_sources.ToolError('Simulated browser did not complete')
            text += '\n' + child['result']['text']
        return dict(text=text, model=profile['model'], metadata={'simulated':True})
