"""Verify fixed scopes and exact reads across work and communication accounts."""
from everythingmcp.provider import ProviderError
from source_fixture import AccountsFixture


class WorkAccounts(AccountsFixture):
    def test_todoist_project_scope_and_pagination(self):
        self.reply(dict(id='42'))
        self.reply(dict(id='project1'))
        adapter, profile = self.connect('todoist',project='project1',token='fixture-token')
        task = dict(id='task2',project_id='project1',content='Check',description='Review notes',
                    due={'date':'2027-06-22'})
        self.reply(dict(results=[task],next_cursor='next-page'))
        self.reply(task)
        rows,more = adapter.search(profile,'notes','page-token')
        self.assertEqual(more,'next-page')
        self.assertEqual(self.requests[-1].url.params['project_id'],'project1')
        row = adapter.read(profile,rows[0]['native_id'])
        self.assertIn('2027-06-22',row['summary'])
        for other in (dict(task,project_id='elsewhere'),dict(task,checked=True)):
            self.reply(other)
            with self.assertRaises(ProviderError):
                adapter.read(profile,'task2')

    def test_asana_multi_project_membership(self):
        self.reply({'data':{'gid':'12'}})
        self.reply({'data':{'gid':'87'}})
        adapter, profile = self.connect('asana',project='87',token='fixture-token')
        task = dict(gid='34',projects=[dict(gid='86'),dict(gid='87')],name='Card',notes='Checkout',
                    permalink_url='https://app.asana.com/0/87/34')
        self.reply(dict(data=[task],next_page={'offset':'n','uri':'https://evil.example/'}))
        self.reply(dict(data=task))
        rows,more = adapter.search(profile,'checkout',None)
        self.assertEqual(more,'n')
        item = adapter.read(profile,rows[0]['native_id'])
        self.assertTrue(item['url'].startswith('https://app.asana.com/'))
        self.reply(dict(data=dict(task,projects=[])))
        with self.assertRaises(ProviderError):
            adapter.read(profile,'34')

    def test_trello_header_only_keys_and_open_cards(self):
        board,card = 'a'*24,'c'*24
        self.reply(dict(id='reader'))
        self.reply(dict(id=board,shortLink='AbCdEf12'))
        adapter, profile = self.connect('trello',board='AbCdEf12',key='f'*32,token='abcd'*16)
        data = dict(id=card,idBoard=board, name='Ticket',desc='Checkout',url='https://trello.com/c/test')
        self.reply([data,dict(data,closed=True)])
        self.reply(data)
        rows,_ = adapter.search(profile,'checkout',None)
        self.assertEqual(len(rows),1)
        self.assertEqual(adapter.read(profile,card)['title'],'Ticket')
        for request in self.requests:
            self.assertNotIn('abcd'*16,str(request.url))
            self.assertIn('oauth_token',request.headers['authorization'])
        self.reply(dict(data,idBoard='f'*24))
        with self.assertRaises(ProviderError):
            adapter.read(profile,card)

    def test_jira_scoped_route_and_fixed_query(self):
        site = 'https://company.atlassian.net'
        cloud = '00000000-1111-2222-3333-444444444444'
        self.reply(dict(cloudId=cloud))
        self.reply(dict(accountId='user-id'))
        self.reply(dict(key='TEST',id='87'))
        adapter, profile = self.connect('jira',site=site,project='TEST',email='reader@example.test',token='fixture-key')
        self.assertNotIn('authorization',self.requests[0].headers)
        fields = dict(summary='A report',project={'key':'TEST','id':'87'},description={
            'type':'doc','content':[{'type':'paragraph','content':[{'type':'text','text':'Details'}]}]})
        issue = dict(key='TEST-1',fields=fields)
        self.reply(dict(issues=[issue],nextPageToken='next'))
        self.reply(issue)
        rows,more = adapter.search(profile,'Details',None)
        self.assertEqual(more,'next')
        self.assertEqual(self.requests[-1].url.host,'api.atlassian.com')
        self.assertEqual(self.requests[-1].url.path,'/ex/jira/'+cloud+'/rest/api/3/search/jql')
        self.assertEqual(self.requests[-1].url.params['jql'],'project = 87 ORDER BY updated DESC')
        self.assertEqual(adapter.read(profile,rows[0]['native_id'])['url'],site+'/browse/TEST-1')
        with self.assertRaises(ProviderError):
            adapter.read(profile,'OTHER-1')
        self.reply(dict(issue,fields=dict(fields,project={'key':'TEST','id':'88'})))
        with self.assertRaises(ProviderError):
            adapter.read(profile,'TEST-1')

    def test_confluence_classic_site_and_space_check(self):
        site = 'https://company.atlassian.net'
        self.reply(dict(accountId='user-id'))
        self.reply(dict(id='42'))
        adapter, profile = self.connect('confluence',site=site,mode='Classic',space='42',
                                        email='reader@example.test',token='fixture-key')
        page = dict(id='78',spaceId='42',title='Notes',status='current',body={'storage':{'value':'<p>Details</p>'}})
        self.reply({'results':[page],'_links':{'next':'https://evil.example/?cursor=next'}})
        self.reply(page)
        rows,more = adapter.search(profile,'details',None)
        self.assertEqual(more,'next')
        self.assertEqual(adapter.read(profile,rows[0]['native_id'])['summary'],'Details')
        self.assertTrue(all(r.url.host=='company.atlassian.net' for r in self.requests))
        self.reply(dict(page,spaceId='21'))
        with self.assertRaises(ProviderError):
            adapter.read(profile,'78')
        with self.assertRaises(ValueError):
            self.connect('confluence',site='https://example.test',space='42',mode='Classic',
                         email='reader@example.test',token='fixture-key')

    def test_mattermost_regular_team_messages_only(self):
        channel,team,key='a'*26,'b'*26,'c'*26
        self.reply(dict(id='u',username='reader'))
        self.reply(dict(id=channel,type='P',team_id=team))
        self.reply(dict(id=team,name='project'))
        adapter, profile = self.connect('mattermost',site='https://chat.example.org',channel=channel,token='fixture-key')
        message = dict(id=key,message='Report',create_at=100000,user_id='reader',channel_id=channel)
        self.reply(dict(order=[key,key+'2'],posts={key:message,key+'2':dict(message,delete_at=123)}))
        self.reply(message)
        rows,_ = adapter.search(profile,'report',None)
        self.assertEqual(len(rows),1)
        self.assertTrue(adapter.read(profile,key)['url'].endswith('/project/pl/'+key))
        self.reply(dict(message,channel_id='d'*26))
        with self.assertRaises(ProviderError):
            adapter.read(profile,key)

    def test_matrix_text_only_and_no_encryption_keys(self):
        room = '!team:example.org'
        for encrypted in (True,False):
            self.reply({'user_id':'@reader:example.org'})
            self.reply({'joined_rooms':[room]})
            if encrypted:
                self.reply({'algorithm':'m.megolm.v1.aes-sha2'})
                with self.assertRaises(ProviderError):
                    self.connect('matrix',site='https://matrix.example.org',room=room,token='fixture-key')
            else:
                self.reply({'errcode':'M_NOT_FOUND'},404)
                adapter, profile = self.connect('matrix',site='https://matrix.example.org',room=room,token='fixture-key')
        message = dict(type='m.room.message',sender='@user:example.org',room_id=room,event_id='$abc',
                       content={'msgtype':'m.text','body':'Report'},origin_server_ts=10000)
        def accessible():
            self.reply({'joined_rooms':[room]})
            self.reply({'errcode':'M_NOT_FOUND'},404)

        accessible()
        self.reply(dict(chunk=[message,dict(message,content={'msgtype':'m.image'})],end='page'))
        accessible()
        self.reply(message)
        rows,more = adapter.search(profile,'report',None)
        self.assertEqual(more,'page')
        item = adapter.read(profile,rows[0]['native_id'])
        self.assertEqual(item['summary'],'Report')
        accessible()
        self.reply(dict(message,room_id='!private:example.org'))
        with self.assertRaises(ProviderError):
            adapter.read(profile,'$abc')
        self.reply({'joined_rooms':[room]})
        self.reply({'algorithm':'m.megolm.v1.aes-sha2'})
        with self.assertRaisesRegex(ProviderError,'unencrypted'):
            adapter.read(profile,'$abc')
        self.reply({'joined_rooms':[]})
        with self.assertRaisesRegex(ProviderError,'joined'):
            adapter.search(profile,'report',None)
        self.assertTrue(self.requests[-1].url.path.endswith('/joined_rooms'))
        self.assertTrue(all(r.method=='GET' and '/keys/' not in r.url.path for r in self.requests))
