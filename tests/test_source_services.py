"""Projection, authentication and scope tests over mocked provider HTTP responses."""
from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet
import httpx

from everythingmcp import sources
from everythingmcp.provider import ProviderError
from everythingmcp.sources import net
from everythingmcp.store import Denied, Store
from source_fixture import AccountsFixture


class ServiceAccounts(AccountsFixture):
    def test_same_service_two_accounts_do_not_share_tokens_results_or_outages(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        store = Store(root/'hitch.sqlite',Fernet.generate_key())
        expired = set()

        def serve(request):
            account = request.url.host.split('.')[0]
            auth = b64decode(request.headers['authorization'].split()[1]).decode()
            if account in expired or auth != f'{account}@example.test/token:{account}-private-credential':
                return httpx.Response(401)
            item = dict(id=12,subject='Checkout',description=account,assignee_id=99)
            if request.url.path.endswith('/me.json'):
                data = dict(user=dict(id=99,role='agent'))
            elif request.url.path.endswith('/assigned.json'):
                data = dict(tickets=[item])
            else:
                data = dict(ticket=item)
            raw = httpx.Response(200,json=data).content
            return httpx.Response(200, stream=httpx.ByteStream(raw))

        self.enterContext(patch.object(net,'_transport',httpx.MockTransport(serve)))
        work, school = [sources.connect(store,dict(provider='zendesk',label=account,confirm=True,
                           settings=dict(email=f'{account}@example.test',subdomain=account,
                                         token=f'{account}-private-credential')), 'owner-secret')['id']
                        for account in ('work','school')]
        both = store.auth(store.create_grant('Main',[work,school],['search','read'])['token'])
        limited = store.auth(store.create_grant('Second',[school],['search','read'])['token'])
        results = store.search(both, 'checkout')
        self.assertEqual({item['account_id'] for item in results['items']},{work,school})
        self.assertEqual({item['native_id'] for item in results['items']},{'12'})
        self.assertNotIn('private-credential',str([results,store.accounts()]))
        self.assertEqual(store.read(both,work,'12')['summary'],'work')
        self.assertEqual(store.read(limited,school,'12')['summary'],'school')
        with self.assertRaises(Denied):
            store.read(limited,work,'12')
        expired.add('school')
        results = store.search(both, 'checkout')
        self.assertEqual([item['account_id'] for item in results['items']],[work])
        self.assertEqual({a['account_id']:a['status'] for a in results['accounts']},
                         {work:'ok',school:'unavailable'})
        self.assertEqual(store.search(limited, 'checkout')['items'],[])
        expired.clear()
        store.revoke(limited['id'])
        self.assertEqual(store.read(both,school,'12')['summary'],'school')

    def test_discord_bot_text_and_channel_only(self):
        token = 'fixture-bot-token.123456'
        self.reply(dict(id='9',bot=True,username='BookBot'))
        self.reply(dict(id='42',guild_id='7',type=0))
        self.reply([])
        adapter, profile = self.connect('discord',channel='42',token=token)
        msg = dict(id='128',author={'username':'Ella'},content='June launch',channel_id='42',type=19,
                   attachments=[{'filename':'secret.txt'}])
        self.reply([msg,dict(msg,id='127',type=6),dict(msg,id='126',content='')])
        self.reply(msg)
        rows,more = adapter.search(profile,'launch','135')
        self.assertEqual(len(rows),1)
        self.assertIsNone(more)
        self.assertEqual(self.requests[-1].url.params['before'],'135')
        row = adapter.read(profile,rows[0]['native_id'])
        self.assertEqual(row['url'],'https://discord.com/channels/7/42/128')
        self.assertEqual(row['sender'],'Ella')
        self.assertNotIn('secret.txt',str(row))
        for req in self.requests:
            self.assertEqual(req.headers['authorization'],'Bot '+token)
            self.assertNotIn(token,str(req.url))
        for other in (dict(msg,channel_id='43'),dict(msg,type=6),dict(msg,content='')):
            self.reply(other)
            with self.assertRaises(ProviderError):
                adapter.read(profile,'128')
        self.reply(dict(id='9',username='Unapproved'))
        with self.assertRaises(ProviderError):
            self.connect('discord',channel='42',token=token)
        self.reply(dict(id='9',bot=True))
        self.reply(dict(id='42',type=1))
        with self.assertRaises(ProviderError):
            self.connect('discord',channel='42',token=token)

    def test_bitbucket_destination_bound_and_open_only(self):
        self.reply({'uuid':'{user}'})
        self.reply({'full_name':'hitch/dev','uuid':'{repo}'})
        self.assertEqual(len(self.requests),0)
        with self.assertRaises(ProviderError):
            self.connect('bitbucket',workspace='hitch',repository='../other',email='user@example.test',token='fixture-token')
        adapter, profile = self.connect('bitbucket',workspace='hitch',repository='dev',
                                        email='user@example.test',token='fixture-token')
        pr = dict(id=53,title='Outage',description='API affected',state='OPEN',
                  author={'display_name':'Author'},destination={'repository':{'uuid':'{repo}'}})
        self.reply({'values':[pr],'next':'https://other.example.test/'})
        self.reply(pr)
        rows,more = adapter.search(profile,'affected',None)
        self.assertEqual(more,2)
        self.assertEqual(self.requests[-1].url.params['state'],'OPEN')
        row = adapter.read(profile,rows[0]['native_id'])
        self.assertEqual(row['url'],'https://bitbucket.org/hitch/dev/pull-requests/53')
        for req in self.requests:
            self.assertEqual(req.url.host,'api.bitbucket.org')
            self.assertEqual(b64decode(req.headers['authorization'].split()[1]),b'user@example.test:fixture-token')
        for other in (dict(pr,state='MERGED'),dict(pr,destination={'repository':{'uuid':'{moved}'}})):
            self.reply(other)
            with self.assertRaises(ProviderError):
                adapter.read(profile,'53')

    def test_zendesk_agent_assignee_and_subdomain(self):
        self.reply({'user':{'id':12,'role':'agent'}})
        self.reply({'tickets':[]})
        credentials = dict(email='agent@example.test',token='fixture-token')
        with self.assertRaises(ProviderError):
            self.connect('zendesk',subdomain='desk.example.test/',**credentials)
        adapter, profile = self.connect('zendesk',subdomain='desk',**credentials)
        ticket = dict(id=71,subject='Delivery',description='Checkout failed',status='open',assignee_id=12,
                      attachments=[{'name':'secret.txt'}])
        self.reply({'tickets':[ticket],'meta':dict(has_more=True,after_cursor='next')})
        self.reply(dict(ticket=ticket))
        rows,more = adapter.search(profile,'checkout','previous')
        self.assertEqual(more,'next')
        req = self.requests[-1]
        self.assertEqual(req.url.path,'/api/v2/users/12/tickets/assigned.json')
        self.assertEqual(req.url.params['page[after]'],'previous')
        self.assertEqual(b64decode(req.headers['authorization'].split()[1]),b'agent@example.test/token:fixture-token')
        row = adapter.read(profile,rows[0]['native_id'])
        self.assertEqual(row['url'],'https://desk.zendesk.com/agent/tickets/71')
        self.assertNotIn('secret.txt',str(row))
        self.reply(dict(ticket=dict(ticket,assignee_id=10)))
        with self.assertRaises(ProviderError):
            adapter.read(profile,'71')

    def test_whatsapp_business_metadata_only_with_scoped_reads(self):
        self.reply({'name':'Bookshop','id':'31'})
        self.reply({'data':[]})
        adapter, profile = self.connect('whatsapp',account='31',token='fixture-token')
        template = dict(id='71',name='reminder',category='UTILITY',language='en',status='APPROVED',
                        components=[dict(text='Private template content')])
        self.reply({'data':[template],'paging':{'next':'https://elsewhere.example.test/?access_token=secret',
                                               'cursors':{'after':'next'}}})
        self.reply({'data':[dict(template,id='91',language='fr'),template]})
        rows,more = adapter.search(profile,'utility','here')
        self.assertEqual(more,'next')
        self.assertEqual(self.requests[-1].url.params['after'],'here')
        row = adapter.read(profile,rows[0]['native_id'])
        self.assertIn('APPROVED',row['summary'])
        self.assertNotIn('Private template',str(row))
        self.assertEqual(self.requests[-1].url.params['name'],'reminder')
        for req in self.requests[1:]:
            self.assertEqual(req.method,'GET')
            self.assertEqual(req.url.host,'graph.facebook.com')
            self.assertTrue(req.url.path.endswith('/31/message_templates'))
            self.assertEqual(req.url.params['fields'],'id,name,language,category,status')
            self.assertNotIn('access_token',req.url.params)
        self.reply({'data':[dict(template,id='90')]})
        with self.assertRaises(ProviderError):
            adapter.read(profile,'71/reminder')

    def test_zoom_no_conference_secrets_or_other_hosts(self):
        self.reply({'id':'user-id'})
        self.reply({'meetings':[]})
        adapter, profile = self.connect('zoom',token='fixture-token')
        event = dict(id=83,topic='Check-in',duration=35,start_time='2027-04-21T12:30:00Z',type=2,host_id='user-id',
                     join_url='https://zoom.us/secret',password='secret',agenda='secret',start_url='secret')
        self.reply({'meetings':[event,dict(event,id=84,type=1)],'next_page_token':'more'})
        self.reply(event)
        rows,more = adapter.search(profile,'check-in','first')
        self.assertEqual(len(rows),1)
        self.assertEqual(more,'more')
        self.assertEqual(self.requests[-1].url.params['type'],'scheduled')
        self.assertEqual(self.requests[-1].url.params['next_page_token'],'first')
        row = adapter.read(profile,rows[0]['native_id'])
        self.assertNotIn('secret',str([rows,row]))
        self.assertIn('35 min',row['summary'])
        for other in (dict(event,type=1),dict(event,host_id='another-user')):
            self.reply(other)
            with self.assertRaises(ProviderError):
                adapter.read(profile,'83')

    def test_airtable_two_text_columns_and_fixed_formula(self):
        self.reply({'id':'usrFixture'})
        self.reply({'records':[]})
        title,body = 'fld'+'A'*14,'fld'+'B'*14
        adapter, profile = self.connect('airtable',base='app'+'A'*14,table='tbl'+'Z'*14,
                                        title=title,body=body,token='fixture-token')
        key = 'rec'+'A'*14
        record = dict(id=key,fields={title:'Books',body:'100 years', 'fldHidden':'Private notes'})
        self.reply({'records':[record],'offset':'next'})
        self.reply({'records':[record]})
        rows,more = adapter.search(profile,'books','first')
        self.assertEqual(more,'next')
        self.assertEqual(self.requests[-1].url.params['offset'],'first')
        row = adapter.read(profile,rows[0]['native_id'])
        self.assertEqual(row['summary'],'100 years')
        self.assertNotIn('Private notes',str([row,rows]))
        self.assertEqual(self.requests[-1].url.params['filterByFormula'],f"RECORD_ID()='{key}'")
        for req in self.requests[1:]:
            self.assertEqual(req.url.params.get_list('fields[]'),[title,body])
            self.assertEqual(req.url.params['returnFieldsByFieldId'],'true')
        with self.assertRaises(ProviderError):
            adapter.read(profile,key+"' OR TRUE()")
        self.assertEqual(len(self.requests),4)
        for bad in (dict(record,fields={title:[{'name':'Attachment'}]}),dict(record,id='rec'+'B'*14)):
            self.reply({'records':[bad]})
            with self.assertRaises(ProviderError):
                adapter.read(profile,key)
