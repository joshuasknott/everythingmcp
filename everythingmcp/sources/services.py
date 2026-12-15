"""Provider-specific read projections. Sender credentials, meeting links and templates stay private."""
from .core import Field, Source, ProviderError, fingerprint, identifier, matches, password, record
from .net import api, basic, bearer

_NUMBER = r'[1-9][0-9]{0,29}'
_LIMIT = 'Item unavailable within the selected account scope.'


class Discord(Source):
    id = 'discord'
    name = 'Discord'
    category = 'Conversations'
    auth_label = 'Bot token'
    guide = ('Use a bot approved for one server text channel with View Channel, Read Message History and '
             'Message Content access. Only visible message text is available. User tokens, DMs and media are excluded.')
    fields = (Field('channel','Channel ID','number',limit=20), password('Bot token',hint='Paste the bot token without the Bot prefix.'))

    @staticmethod
    def _get(s, path, **params):
        token = identifier(s['token'],r'[A-Za-z0-9._-]{20,512}')
        return api('https://discord.com/api/v10'+path, headers={'Authorization':'Bot '+token,
                   'User-Agent':'DiscordBot (https://withhitch.vercel.app/, 1.0)'},params=params)

    def identity(self, s):
        bot = self._get(s,'/users/@me')
        if bot.get('bot') is not True:
            raise ProviderError('Use a dedicated Discord bot token.')
        channel = self._get(s,'/channels/'+s['channel'])
        if (channel.get('id')!=s['channel'] or channel.get('type') not in (0,5)
                or channel.get('guild_id') != s.get('guild', channel.get('guild_id'))):
            raise ProviderError('Choose a Discord server text or announcement channel.')
        s['guild'] = identifier(channel.get('guild_id'),_NUMBER)
        self._get(s,'/channels/'+s['channel']+'/messages',limit=1)
        return f'{bot["username"]} · Bot {bot["id"]} · Channel {s["channel"]}'

    @staticmethod
    def _row(s, msg):
        if msg.get('channel_id') != s['channel'] or msg.get('type') not in (0,19):
            raise ProviderError(_LIMIT)
        if not msg.get('content'):
            raise ProviderError('No visible text. Check the bot’s Message Content access.')
        key = identifier(msg['id'],_NUMBER)
        author = msg['author']['username']
        return record(key,'Message from '+author,msg['content'],msg.get('timestamp'),'chat',sender=author,
                      url=f'https://discord.com/channels/{s["guild"]}/{s["channel"]}/{key}')

    def search(self, s, q, cursor):
        params = {'limit':15}
        if cursor:
            params['before'] = identifier(cursor,_NUMBER)
        data = self._get(s,'/channels/'+s['channel']+'/messages',**params)
        rows = [self._row(s,m) for m in data if m.get('type') in (0,19) and m.get('content')]
        return [r for r in rows if matches(r,q)], data[-1]['id'] if len(data)==15 else None

    def read(self, s, native):
        return self._row(s,self._get(s,'/channels/'+s['channel']+'/messages/'+identifier(native,_NUMBER)))


class Bitbucket(Source):
    id = 'bitbucket'
    name = 'Bitbucket Cloud'
    category = 'Development'
    auth_label = 'API token'
    guide = ('Browse open pull requests in one repository. Grant your Atlassian API token read access to '
             'the account, repository and pull requests. Diffs and inline comments are excluded.')
    fields = (Field('workspace','Workspace slug',limit=100),Field('repository','Repository slug',limit=100),
              Field('email','Atlassian email','email',limit=254),password('API token'))

    @staticmethod
    def _get(s,path,**params):
        return api('https://api.bitbucket.org/2.0'+path,headers=basic(s['email'],s['token']),params=params)

    def identity(self,s):
        for key in ('workspace','repository'):
            identifier(s[key],r'[A-Za-z0-9_-][A-Za-z0-9._-]*')
        user = self._get(s,'/user')
        s['slug'] = s['workspace']+'/'+s['repository']
        repo = self._get(s,'/repositories/'+s['slug'])
        if repo['full_name'].casefold() != s['slug'].casefold() or repo['uuid'] != s.get('repo_id',repo['uuid']):
            raise ProviderError(_LIMIT)
        s['repo_id'] = repo['uuid']
        return f'{user["uuid"]} · {s["slug"]}'

    @staticmethod
    def _row(s,pr):
        if pr['destination']['repository']['uuid'] != s['repo_id'] or pr.get('state')!='OPEN':
            raise ProviderError(_LIMIT)
        key = identifier(str(pr['id']),_NUMBER)
        return record(key,pr['title'],pr.get('description'),pr.get('updated_on'),'pull_request',
                      sender=(pr.get('author') or {}).get('display_name'),
                      url=f'https://bitbucket.org/{s["slug"]}/pull-requests/{key}')

    def search(self,s,q,cursor):
        number = int(cursor or 1)
        page = self._get(s,'/repositories/'+s['slug']+'/pullrequests',state='OPEN',page=number,pagelen=15)
        rows = [self._row(s,pr) for pr in page['values']]
        return [r for r in rows if matches(r,q)],number+1 if page.get('next') else None

    def read(self,s,native):
        return self._row(s,self._get(s,'/repositories/'+s['slug']+'/pullrequests/'+identifier(native,_NUMBER)))


class Zendesk(Source):
    id = 'zendesk'
    name = 'Zendesk'
    category = 'Business'
    auth_label = 'API token'
    guide = ('Read tickets assigned to your own Zendesk agent account. Only the subject, original description, '
             'status and update time are available. Comments and attachments stay outside this connection.')
    fields = (Field('subdomain','Zendesk subdomain',hint='For supportteam.zendesk.com enter supportteam.',limit=63),
              Field('email','Agent email','email',limit=254),password('API token'))

    def prepare(self,s,store):
        name = identifier(s['subdomain'].lower(),r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?')
        s['base'] = 'https://'+name+'.zendesk.com'
        if '/' in s['email']:
            raise ValueError('Use the email address of the Zendesk agent.')
        return s

    @staticmethod
    def _get(s,path,**params):
        return api(s['base']+'/api/v2'+path,headers=basic(s['email']+'/token',s['token']),params=params)

    def identity(self,s):
        user = self._get(s,'/users/me.json')['user']
        if user.get('role') not in ('agent','admin') or str(user['id']) != s.get('user',str(user['id'])):
            raise ProviderError('Choose an active Zendesk agent account.')
        s['user'] = identifier(str(user['id']),_NUMBER)
        self._get(s,'/users/'+s['user']+'/tickets/assigned.json', **{'page[size]':1,'sort':'-updated_at'})
        return f'{s["subdomain"]} · Agent {s["user"]}'

    @staticmethod
    def _row(s,ticket):
        if str(ticket.get('assignee_id')) != s['user'] or ticket.get('status') == 'deleted':
            raise ProviderError(_LIMIT)
        key = identifier(str(ticket['id']),_NUMBER)
        text = ticket.get('status','') + '\n' + (ticket.get('description') or '')
        return record(key, ticket.get('subject'), text.strip(), ticket.get('updated_at'), 'ticket',
                      url=s['base']+'/agent/tickets/'+key)

    def search(self,s,q,cursor):
        args = {'page[size]':15,'sort':'-updated_at'}
        if cursor:
            args['page[after]'] = cursor
        page = self._get(s,'/users/'+s['user']+'/tickets/assigned.json', **args)
        rows = [self._row(s,t) for t in page['tickets'] if t.get('status')!='deleted']
        meta = page.get('meta') or {}
        return [r for r in rows if matches(r,q)], meta.get('after_cursor') if meta.get('has_more') else None

    def read(self,s,native):
        ticket = self._get(s,'/tickets/'+identifier(native,_NUMBER)+'.json')['ticket']
        return self._row(s,ticket)


class WhatsApp(Source):
    id = 'whatsapp'
    name = 'WhatsApp Business'
    category = 'Business'
    guide = ('Business message template metadata only. See names, languages, categories and review status '
             'for one WhatsApp Business account. No chats, messages, customer numbers, template text or sending.')
    fields = (Field('account','WhatsApp Business account ID','number',limit=30),
              password('Meta access token',hint='Use a token authorized for whatsapp_business_management.'))
    base = 'https://graph.facebook.com/v27.0/'

    def identity(self,s):
        user = api(self.base+s['account'],headers=bearer(s['token']),params={'fields':'id,name'})
        if user.get('id') != s['account']:
            raise ProviderError(_LIMIT)
        self._page(s,limit=1)
        return f'{user["name"]} · WABA {user["id"]}'

    def _page(self,s,**params):
        params['fields'] = 'id,name,language,category,status'
        return api(self.base+s['account']+'/message_templates',headers=bearer(s['token']),params=params)

    @staticmethod
    def _row(template):
        name = identifier(template['name'],r'[A-Za-z0-9_]{1,512}')
        key = identifier(template['id'],_NUMBER)
        summary = ' · '.join(template[k] for k in ('language','category','status'))
        # The name allows a second account-scoped lookup. A global Graph
        # object-ID request could escape a token's selected business account.
        return record(key+'/'+name,name,summary,kind='template')

    def search(self,s,q,cursor):
        page = self._page(s,limit=15,**({'after':cursor} if cursor else {}))
        rows = [self._row(t) for t in page['data']]
        paging = page.get('paging') or {}
        return [r for r in rows if matches(r,q)],paging['cursors']['after'] if paging.get('next') else None

    def read(self,s,native):
        key,_,name = native.partition('/')
        identifier(key,_NUMBER)
        data = self._page(s,name=identifier(name,r'[A-Za-z0-9_]{1,512}'),limit=100)
        for template in data['data']:
            if template['id']==key and template['name']==name:
                return self._row(template)
        raise ProviderError(_LIMIT)


class Zoom(Source):
    id = 'zoom'
    name = 'Zoom meetings'
    category = 'Business'
    guide = ('Use a user-level Zoom OAuth token. Read scheduled meetings you host, with titles, start times '
             'and durations. Join and start links, passwords, participants and recordings are excluded.')
    fields = (password('Zoom access token',hint='Allow profile and meeting reads. Reconnect when the token expires.'),)
    base = 'https://api.zoom.us/v2'

    def identity(self,s):
        user = api(self.base+'/users/me',headers=bearer(s['token']))
        if user['id']!=s.get('user',user['id']):
            raise ProviderError(_LIMIT)
        s['user'] = identifier(user['id'])
        self._page(s,page_size=1)
        return 'Zoom · '+s['user']

    def _page(self,s,**params):
        return api(self.base+'/users/me/meetings',headers=bearer(s['token']),params={'type':'scheduled',**params})

    @staticmethod
    def _row(s,meeting):
        if meeting.get('host_id') != s['user'] or meeting.get('type') not in (2,3,8):
            raise ProviderError(_LIMIT)
        key = identifier(str(meeting['id']),_NUMBER)
        fields = [meeting.get('start_time'),meeting.get('timezone')]
        if meeting.get('duration'):
            fields.append(str(meeting['duration'])+' min')
        return record(key,meeting.get('topic'),' · '.join(filter(None,fields)),meeting.get('start_time'),'meeting')

    def search(self,s,q,cursor):
        page = self._page(s,page_size=15,**({'next_page_token':cursor} if cursor else {}))
        rows = [self._row(s,m) for m in page['meetings'] if m.get('type') in (2,3,8)]
        return [r for r in rows if matches(r,q)],page.get('next_page_token') or None

    def read(self,s,native):
        item = api(self.base+'/meetings/'+identifier(native,_NUMBER),headers=bearer(s['token']))
        return self._row(s,item)


class Airtable(Source):
    id = 'airtable'
    name = 'Airtable'
    category = 'Databases'
    auth_label = 'Personal token'
    guide = ('Use a personal access token with data.records:read for one base. Share only the record ID, '
             'creation date and two text fields from one table. Use full IDs from Airtable’s API reference.')
    fields = (Field('base','Base ID',placeholder='app…'),Field('table','Table ID',placeholder='tbl…'),
              Field('title','Title field ID',placeholder='fld…'),Field('body','Text field ID',placeholder='fld…'),
              password('Personal access token'))
    api_root = 'https://api.airtable.com/v0/'

    def identity(self,s):
        for key,prefix in (('base','app'),('table','tbl'),('title','fld'),('body','fld')):
            identifier(s[key],prefix+'[A-Za-z0-9]{14,32}')
        user = api(self.api_root+'meta/whoami',headers=bearer(s['token']))
        self._page(s,pageSize=1)
        return f'{user["id"]} · Table {s["table"]} · {fingerprint(s["base"],s["title"],s["body"])}'

    def _page(self,s,**params):
        params.update({'fields[]':[s['title'],s['body']], 'returnFieldsByFieldId':'true'})
        return api(self.api_root+s['base']+'/'+s['table'],headers=bearer(s['token']),params=params)

    @staticmethod
    def _row(s,row):
        title = row['fields'].get(s['title'],'')
        body = row['fields'].get(s['body'],'')
        if not isinstance(title,str) or not isinstance(body,str):
            raise ProviderError('Choose two text fields without linked records or attachments.')
        return record(identifier(row['id'],r'rec[A-Za-z0-9]{14,32}'),title,body,row.get('createdTime'),'row')

    def search(self,s,q,cursor):
        data = self._page(s,pageSize=15,**({'offset':cursor} if cursor else {}))
        rows = [self._row(s,r) for r in data['records']]
        return [r for r in rows if matches(r,q)],data.get('offset')

    def read(self,s,native):
        key = identifier(native,r'rec[A-Za-z0-9]{14,32}')
        # Keep the projection on read, including when other table columns
        # contain secrets. The client can never supply a formula.
        data = self._page(s,filterByFormula=f"RECORD_ID()='{key}'",pageSize=1)
        if len(data['records'])!=1:
            raise ProviderError(_LIMIT)
        return self._row(s,data['records'][0])
