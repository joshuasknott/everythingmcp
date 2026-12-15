"""Read text in one channel or unencrypted Matrix room. No media or read receipts."""
from datetime import datetime, timezone
import json
from urllib.parse import quote

from .core import Field, ProviderError, Source, fingerprint, identifier, matches, password, record
from .net import api, bearer, fetch, origin

_MM = r'[a-z0-9]{26}'
_EVENT = r'\$[A-Za-z0-9_:+.=-]{1,254}'
_MISSING = 'The requested message is unavailable in the selected conversation.'


def _time(milliseconds):
    return datetime.fromtimestamp(milliseconds/1000, timezone.utc).isoformat()


class _Conversation(Source):
    category = 'Conversations'

    def prepare(self,s,store):
        s['site'] = origin(s['site'])
        return s

    @staticmethod
    def _get(s,path,**params):
        return api(s['site']+path, headers=bearer(s['token']), params=params)


class Mattermost(_Conversation):
    id = 'mattermost'
    name = 'Mattermost'
    guide = ('Choose one regular team channel and a dedicated access token for that Mattermost server. '
             'Search text posts without unread updates, direct messages or attachments.')
    fields = (Field('site','Mattermost site','url',placeholder='https://chat.example.org'),
              Field('channel','Channel ID',hint='Use the 26-character channel identifier from channel information.'),
              password())

    def identity(self,s):
        channel = identifier(s['channel'],_MM)
        user = self._get(s,'/api/v4/users/me')
        details = self._get(s,'/api/v4/channels/'+channel)
        if details.get('id') != channel or details.get('type') not in ('O','P') or details.get('delete_at'):
            raise ProviderError('Choose an active public or private team channel.')
        team = self._get(s,'/api/v4/teams/'+identifier(details['team_id'],_MM))
        if team.get('id') != details['team_id']:
            raise ProviderError(_MISSING)
        s['team'] = identifier(team['name'],r'[a-zA-Z0-9_-]{1,128}')
        return user['username'] + ' · Channel ' + channel + ' · ' + fingerprint(s['site'], user['id'])

    @staticmethod
    def _row(s, post):
        if post.get('channel_id')!=s['channel'] or post.get('delete_at') or post.get('type'):
            raise ProviderError(_MISSING)
        key = identifier(post['id'],_MM)
        return record(key, 'Post in '+s['team'],post.get('message'),_time(post['create_at']),'chat',
                      sender=post.get('user_id'),url=f'{s["site"]}/{s["team"]}/pl/{key}')

    def search(self,s,q,cursor):
        path = '/api/v4/channels/'+s['channel']+'/posts'
        number = int(cursor or 0)
        data = self._get(s,path,page=number,per_page=15)
        rows = []
        for key in data['order']:
            post = data['posts'][key]
            if not post.get('delete_at') and not post.get('type') and post.get('message'):
                row = self._row(s,post)
                if matches(row,q):
                    rows.append(row)
        return rows, number+1 if len(data['order'])==15 else None

    def read(self,s,native):
        return self._row(s,self._get(s,'/api/v4/posts/'+identifier(native,_MM)))


class Matrix(_Conversation):
    id = 'matrix'
    name = 'Matrix'
    guide = ('Use an access token for one unencrypted room you have joined. '
             'Only text messages, notices and emotes are supported. Hitch never requests encryption keys.')
    fields = (Field('site','Homeserver URL','url',placeholder='https://matrix.example.org'),
              Field('room','Room ID',hint='Use the internal room ID starting with !, without a permalink or alias.'),
              password())
    base = '/_matrix/client/v3'

    def _room(self,s):
        return self.base+'/rooms/'+quote(s['room'],safe='')

    def identity(self,s):
        room = identifier(s['room'],r'![A-Za-z0-9_:+.=-]{1,254}')
        user = self._get(s,self.base+'/account/whoami')
        self._check_room(s)
        return f'{user["user_id"]} · Room {fingerprint(s["site"], room)}'

    def _check_room(self,s):
        # A room may enable encryption or the user may leave after initial
        # authorization. Older plaintext events can remain readable upstream.
        joined = self._get(s,self.base+'/joined_rooms')
        if s['room'] not in joined['joined_rooms']:
            raise ProviderError('Choose a Matrix room this account has joined.')
        raw,_ = fetch(s['site']+self._room(s)+'/state/m.room.encryption/',headers=bearer(s['token']),statuses=(200,404))
        data = json.loads(raw)
        if data.get('errcode') != 'M_NOT_FOUND' or 'algorithm' in data:
            raise ProviderError('Choose an unencrypted Matrix room.')

    @staticmethod
    def _row(s,event):
        if event.get('room_id',s['room'])!=s['room'] or event.get('type') != 'm.room.message':
            raise ProviderError(_MISSING)
        content = event['content']
        if content.get('msgtype') not in ('m.text','m.notice','m.emote') or not isinstance(content.get('body'),str):
            raise ProviderError(_MISSING)
        key = identifier(event['event_id'],_EVENT)
        url = 'https://matrix.to/#/'+quote(s['room'],safe='!:')+'/'+quote(key,safe='$:')
        return record(key,'Message from '+event['sender'],content['body'],_time(event['origin_server_ts']),
                      'chat',sender=event['sender'],url=url)

    def search(self,s,q,cursor):
        self._check_room(s)
        params = dict(dir='b',limit=15)
        if cursor:
            params['from'] = cursor
        page = self._get(s,self._room(s)+'/messages',**params)
        rows = []
        for event in page['chunk']:
            if event.get('type')=='m.room.encrypted':
                raise ProviderError('The selected Matrix conversation contains encrypted events.')
            if event.get('type')!='m.room.message' or event.get('content',{}).get('msgtype') not in (
                    'm.text','m.notice','m.emote'):
                continue
            row = self._row(s,event)
            if matches(row,q):
                rows.append(row)
        end = page.get('end')
        return rows, end if end != cursor else None

    def read(self,s,native):
        key = quote(identifier(native,_EVENT), safe='')
        self._check_room(s)
        return self._row(s,self._get(s,self._room(s)+'/event/'+key))
