"""Owner limits and dispatch accounting. Amounts are integer millionths of USD.

Use one SQLite write transaction for the final limit check and reservation.
Book dispatched work independently of expiring tasks. Never release an
estimate just because a client cancelled or a transport failed.
"""
import hashlib
import json
import re

from .registry import key, encode
from .agents.endpoints import PAID_APIS

ROUTES = ('research', 'coding', 'browser', 'review', 'writing', 'general')
APIS = ('openai', 'anthropic', *PAID_APIS)
MONTH = "unixepoch(?,'unixepoch','start of month')"
MICRO = 1_000_000


class Limit(ValueError):
    """A policy prevented dispatch. This is safe to show to the initiating app."""


def _amount(value):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,6})?', value):
        raise ValueError('Enter USD amounts below 1,000,000 with at most six decimal places')
    whole, _, fraction = value.partition('.')
    return int(whole)*MICRO + int(fraction.ljust(6, '0'))


def _usd(value):
    if value is None:
        return None
    return f'{value//MICRO}.{value%MICRO:06d}'.rstrip('0').rstrip('.')


def _policy(db, target, provider):
    row = db.execute('SELECT * FROM hitch_limits WHERE id=?', (target,)).fetchone()
    policy = json.loads(row['policy']) if row else {}
    group = db.execute('SELECT * FROM hitch_provider_limits WHERE provider=?', (provider,)).fetchone()
    return dict(policy, shared=group['ceiling'] if group else None,
                revision=(row['revision'] if row else '')+'.'+(group['revision'] if group else ''))


def routes(db, agents):
    """Only reveal routing preferences for the app's own profiles."""
    shared = {agent['id'] for agent in agents}
    for row in db.execute('SELECT id, policy FROM hitch_limits'):
        if row['id'] in shared:
            policy = json.loads(row['policy'])
            if policy.get('route'):
                yield dict(agent_id=row['id'], route=policy['route'], tier=policy['tier'])


def _provider_total(db, provider, now):
    return db.execute(f"""SELECT COALESCE(SUM(estimate),0) FROM hitch_usage
                       WHERE provider=? AND started>={MONTH}""", (provider,now)).fetchone()[0]


def _settings(provider, policy):
    settings = dict(monthly_tasks=policy.get('monthly_tasks'), route=policy.get('route', ''),
                    tier=policy.get('tier', 'preferred'))
    if provider in APIS:
        settings.update(input_rate=_usd(policy.get('input_rate')), output_rate=_usd(policy.get('output_rate')),
                        monthly_usd=_usd(policy.get('monthly_usd')), provider_usd=_usd(policy['shared']))
    return settings


def validate_settings(provider, update):
    """One owner edit and portable restore validation path."""
    required = {'monthly_tasks', 'route', 'tier'}
    if provider in APIS:
        required |= {'input_rate', 'output_rate', 'monthly_usd', 'provider_usd'}
    if not isinstance(update, dict) or update.keys() != required:
        raise ValueError('Review all the limit and routing settings before saving')
    count = update['monthly_tasks']
    if count is not None and (type(count) is not int or not 0 <= count <= 1_000_000):
        raise ValueError('Use a whole number from 0 to 1,000,000 for monthly tasks')
    if update['route'] not in ('', *ROUTES) or update['tier'] not in ('preferred','backup'):
        raise ValueError('Choose a supported task and priority')
    new = dict(update)
    shared = None
    if provider in APIS:
        shared = _amount(new.pop('provider_usd'))
        for field in ('input_rate','output_rate','monthly_usd'):
            new[field] = _amount(update[field])
        if (new['input_rate'] is None) != (new['output_rate'] is None) or 0 in (
                new['input_rate'],new['output_rate']):
            raise ValueError('Enter both positive rates or leave both blank')
        if new['monthly_usd'] is not None and not new['input_rate']:
            raise ValueError('Enter input and output rates to enable a spending limit')
    return new, shared


def _usage(db, target, now, policy):
    count, spent = db.execute(f"""SELECT count(*),COALESCE(SUM(estimate),0) FROM hitch_usage
                                 WHERE connection=? AND started>={MONTH}""", (target,now)).fetchone()
    carry = policy.get('carry')
    if carry and carry['month'] == db.execute("SELECT strftime('%Y-%m',?,'unixepoch')", (now,)).fetchone()[0]:
        count += carry['tasks']
        spent += carry['estimate']
    return count, spent


def _installation(db):
    # Stable one-way tag for deduplicating aggregate holds from one source.
    # The randomly encrypted verifier itself never leaves this database.
    verifier = db.execute('SELECT verifier FROM hitch_key WHERE id=1').fetchone()[0]
    return hashlib.sha256(b'hitch portable accounting v1' + verifier).hexdigest()


def portable_snapshot(db, target, provider):
    policy = _policy(db, target, provider)
    now, month = db.execute("SELECT unixepoch(),strftime('%Y-%m','now')").fetchone()
    tasks, estimate = _usage(db, target, now, policy)
    return dict(policy=_settings(provider, policy), month=month, tasks=tasks, estimate=estimate,
                total=_provider_total(db, provider, now), source=_installation(db))


def validate_snapshot(provider, snapshot):
    if (not isinstance(snapshot, dict) or set(snapshot) != {'policy','month','tasks','estimate','total','source'}
            or not isinstance(snapshot['source'], str) or not re.fullmatch('[a-f0-9]{64}', snapshot['source'])
            or not isinstance(snapshot['month'], str) or not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])', snapshot['month'])
            or any(type(snapshot[k]) is not int or not 0 <= snapshot[k] <= 10**15
                   for k in ('tasks', 'estimate', 'total')) or snapshot['total'] < snapshot['estimate']):
        raise ValueError('Invalid imported usage settings')
    return validate_settings(provider, snapshot['policy'])


def restore_private(db, target, provider, snapshot):
    """Called in the same write transaction as installing a new private profile."""
    policy, shared = validate_snapshot(provider, snapshot)
    group = db.execute('SELECT ceiling FROM hitch_provider_limits WHERE provider=?', (provider,)).fetchone()
    if shared is not None and (not group or group[0] is None or group[0] > shared):
        existing = db.execute("""SELECT 1 FROM hitch_connections WHERE id<>? AND role='agent'
                                 AND json_extract(public, '$.kind')=? LIMIT 1""", (target, provider)).fetchone()
        if existing:
            raise ValueError('First set this provider’s existing monthly limit to $' + _usd(shared) +
                             ' or less in Usage and limits. Import will not change another profile’s settings.')
        db.execute('INSERT OR REPLACE INTO hitch_provider_limits VALUES(?,?,?)', (provider, key(), shared))
    now, month = db.execute("SELECT unixepoch(),strftime('%Y-%m','now')").fetchone()
    if snapshot['month'] > month:
        raise ValueError('The package usage period is in the future. Check the computer clock.')
    if snapshot['month'] == month:
        if snapshot['tasks'] or snapshot['estimate']:
            policy['carry'] = {k:snapshot[k] for k in ('month', 'tasks', 'estimate')}
        if provider in APIS and snapshot['total'] and snapshot['source'] != _installation(db):
            # A single, non-task debit survives grant and connection removal,
            # just like reservations. Several profiles from the same source
            # must neither duplicate this spend nor roll it back on reimport.
            tag = 'transfer:' + provider + ':' + month + ':' + snapshot['source']
            db.execute("""INSERT INTO hitch_usage(task,connection,provider,started,estimate,settled)
                          VALUES(?, 'transfer', ?, ?, ?, 1)
                          ON CONFLICT(task) DO UPDATE SET estimate=MAX(estimate,excluded.estimate)""",
                       (tag, provider, now, snapshot['total']))
    db.execute('INSERT INTO hitch_limits VALUES(?,?,?)', (target, key(), encode(policy)))


def manage(store, data, *, save):
    """Owner view. App-facing discovery never contains spend or other app activity."""
    target = data['id']
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE' if save else 'BEGIN')
        row = db.execute("SELECT public FROM hitch_connections WHERE id=? AND role='agent'", (target,)).fetchone()
        if not row:
            raise ValueError('Agent unavailable')
        provider = json.loads(row['public'])['kind']
        policy = _policy(db, target, provider)
        if save:
            if data.get('confirm') is not True or policy['revision'] != data.get('revision'):
                raise ValueError('Reopen Usage and limits to confirm the current settings')
            new, shared = validate_settings(provider, data.get('policy'))
            if provider in APIS and shared != policy['shared']:
                db.execute('INSERT OR REPLACE INTO hitch_provider_limits VALUES(?,?,?)',
                           (provider,key(),shared))
            if 'carry' in policy:
                new['carry'] = policy['carry']
            db.execute('INSERT OR REPLACE INTO hitch_limits VALUES(?,?,?)', (target,key(),encode(new)))
            db.execute("INSERT INTO audit(grant_id,event,outcome) VALUES('owner','agent_limits','changed')")
            policy = _policy(db, target, provider)

        now = db.execute('SELECT unixepoch()').fetchone()[0]
        months = []
        for entry in db.execute("""SELECT strftime('%Y-%m',started,'unixepoch') mo, count(*) calls,
                       SUM(input_tokens) inputs,SUM(output_tokens) outputs,SUM(estimate) cost,
                       SUM(estimate IS NOT NULL AND settled=0) held, SUM(estimate IS NULL) unpriced
                       FROM hitch_usage WHERE connection=? GROUP BY mo ORDER BY mo DESC LIMIT 6""", (target,)):
            months.append(dict(month=entry['mo'], tasks=entry['calls'], input_tokens=entry['inputs'],
                               output_tokens=entry['outputs'], usd=_usd(entry['cost']),
                               held=entry['held'], unpriced=entry['unpriced']))
        settings = _settings(provider, policy)
        group_total = _usd(_provider_total(db, provider, now)) if provider in APIS else None
        month = db.execute("SELECT strftime('%Y-%m','now')").fetchone()[0]
        carry = policy.get('carry')
        if carry and carry['month'] == month:
            if not months or months[0]['month'] != month:
                months.insert(0, dict(month=month, tasks=0, input_tokens=None, output_tokens=None,
                                      usd=None, held=0, unpriced=0))
                months = months[:6]
            current = months[0]
            current['tasks'] += carry['tasks']
            if carry['estimate']:
                current['usd'] = _usd(_usage(db, target, now, policy)[1])
        return dict(policy=settings, revision=policy['revision'], routes=ROUTES, months=months, month=month,
                    provider_total=group_total)


def _cost(policy, inputs, outputs):
    # Round up at the microdollar, including very small nonzero requests.
    return (inputs*policy['input_rate'] + outputs*policy['output_rate'] + MICRO-1)//MICRO


def quote(db, agent, prompt, *, now=None):
    """Estimate locally. No speculative calls and no disclosure to candidate providers."""
    target, provider = agent['id'], agent['kind']
    now = now or db.execute('SELECT unixepoch()').fetchone()[0]
    policy = _policy(db, target, provider)
    count, spent = _usage(db, target, now, policy)
    if policy.get('monthly_tasks') is not None and count >= policy['monthly_tasks']:
        raise Limit('Monthly task limit reached for this profile. Check Usage and limits.')
    amount = None
    if policy.get('input_rate'):
        # One token per UTF-8 byte plus framing allowance and the entire output
        # allowance. This is an estimate, never a provider-side billing cap.
        amount = _cost(policy, len(prompt.encode('utf-8')) + 128, agent['max_output_tokens'])
        if policy['monthly_usd'] is not None and spent + amount > policy['monthly_usd']:
            raise Limit('Estimated request exceeds this profile’s remaining monthly budget')
    if policy['shared'] is not None:
        if amount is None:
            raise Limit('A provider budget requires rates on this profile. Check Usage and limits.')
        if _provider_total(db, provider, now) + amount > policy['shared']:
            raise Limit('Estimated request exceeds this provider’s remaining monthly budget')
    return dict(revision=policy['revision'], estimate=amount)


def reserve(db, task_id, agent, prompt, expected):
    now = db.execute('SELECT unixepoch()').fetchone()[0]
    current = quote(db, agent, prompt, now=now)
    if current != expected and (expected or current['revision'] != '.'):
        raise Limit('Limits or routing changed. Review this task again before dispatch.')
    db.execute('INSERT INTO hitch_usage(task,connection,provider,estimate,started) VALUES(?,?,?,?,?)',
               (task_id,agent['id'],agent['kind'],current['estimate'],now))
    return _policy(db, agent['id'], agent['kind'])


def settle(db, task_id, policy, result):
    """Only replace a reservation when a complete usage report is available."""
    usage = result.get('metadata', {}).get('usage') or {}
    values = [usage.get(k) for k in ('input_tokens','output_tokens')]
    if any(type(v) is not int or not 0 <= v <= 1_000_000_000 for v in values) or not all(values):
        return
    amount = _cost(policy, *values) if policy.get('input_rate') else None
    db.execute("""UPDATE hitch_usage SET input_tokens=?,output_tokens=?,estimate=?,settled=1
                  WHERE task=?""", (*values, amount, task_id))


def owner_estimate(payload):
    return _usd(payload.get('quote', {}).get('estimate'))
