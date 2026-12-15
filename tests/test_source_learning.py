"""No university accounts. Structured fixtures for approved learning platform APIs."""
from urllib.parse import parse_qs

from everythingmcp.provider import ProviderError
from source_fixture import AccountsFixture


class LearningAccounts(AccountsFixture):
    def setUp(self):
        super().setUp()
        self.settings = dict(site='https://learn.example.edu',course='47',token='institution-token')

    def brightspace(self, data, resource='Assignments'):
        self.reply([dict(ProductCode='lp',LatestVersion='1.89'),dict(ProductCode='le',LatestVersion='1.88')])
        self.reply({'Identifier':'999'})
        self.reply(data)
        return self.connect('brightspace',resource=resource,**self.settings)

    def test_brightspace_discovery_and_course_assignment(self):
        data = [dict(Id=2,Name='Essay',CustomInstructions={'Html':'<p>Read theory</p>'}, DueDate='2027-03-15',
                     Attachments=[dict(FileId=1)],TotalUsersWithFeedback=50)]
        source,settings = self.brightspace(data)
        self.assertNotIn('authorization', self.requests[0].headers)
        self.assertEqual(self.requests[1].url.path,'/d2l/api/lp/1.89/users/whoami')
        self.assertEqual(self.requests[2].url.path,'/d2l/api/le/1.88/47/dropbox/folders/')
        self.reply(data)
        item = source.read(settings,'2')
        self.assertEqual(item['summary'],'Due · 2027-03-15\nRead theory')
        self.assertNotIn('Feedback',str(item))
        self.assertIn('ou=47', item['url'])
        self.reply([])
        with self.assertRaises(ProviderError):
            source.read(settings,'2')

    def test_brightspace_visibility_and_no_external_topic_fetch(self):
        data = {'Modules':[dict(Title='Term 1',Modules=[dict(Title='Private',IsLocked=True,
                 Topics=[dict(TopicId=4,Title='Restricted')])],Topics=[
                 dict(TopicId=5,Title='Welcome',Url='https://external.example'),
                 dict(TopicId=6,Title='Hidden',IsHidden=True)])]}
        source,settings = self.brightspace(data,'Course topics')
        self.reply(data)
        rows,_ = source.search(settings,'',None)
        self.assertEqual([r['title'] for r in rows],['Welcome'])
        self.assertEqual(rows[0]['summary'],'Term 1')
        self.assertTrue(all(r.url.host == 'learn.example.edu' for r in self.requests))
        self.assertTrue(all(b'ignoreDate' not in r.url.query for r in self.requests))

    def test_canvas_link_is_never_used_as_destination(self):
        assignment = dict(id=5,course_id=47,name='Report',description='<p>Details</p>',due_at='2027-01-01')
        self.reply(dict(id=1))
        self.reply([])
        source,settings = self.connect('canvas',**self.settings)
        self.reply([assignment,dict(assignment,id=2,published=False)],link='<https://other.example>; rel="next"')
        rows,more = source.search(settings,'',None)
        self.assertEqual(len(rows),1)
        self.reply([])
        source.search(settings,'',more)
        self.assertEqual(self.requests[-1].url.params['page'],'2')
        self.assertEqual(self.requests[-1].url.host,'learn.example.edu')
        self.reply(dict(assignment,course_id=98))
        with self.assertRaises(ProviderError):
            source.read(settings,'5')
        self.reply(dict(assignment,locked_for_user=True))
        with self.assertRaises(ProviderError):
            source.read(settings,'5')

    def test_canvas_page_projects_text_only(self):
        self.reply(dict(id=1))
        self.reply([])
        source,settings = self.connect('canvas',resource='Pages',**self.settings)
        self.reply(dict(page_id=7,title='Reading',url='reading',body='<p>Notes</p><script>hidden</script>'))
        result = source.read(settings,'7')
        self.assertEqual(result['summary'],'Notes')
        self.assertTrue(result['url'].endswith('/courses/47/pages/reading'))

    def test_moodle_functions_and_course_guard(self):
        assignment = dict(cmid=3,name='Write',intro='Submit one page',duedate=1900000000)
        self.reply(dict(userid=8))
        self.reply(dict(courses=[dict(id=47,assignments=[assignment])]))
        source,settings = self.connect('moodle',**dict(self.settings,site='https://learn.example.edu/moodle'))
        self.reply(dict(courses=[dict(id=47,assignments=[assignment])]))
        row = source.read(settings,'3')
        self.assertIn('Submit one page',row['summary'])
        self.assertEqual(self.requests[-1].url.path,'/moodle/webservice/rest/server.php')
        self.assertFalse(self.requests[-1].url.query)
        body = parse_qs(self.requests[-1].content.decode())
        self.assertEqual(body['courseids[0]'],['47'])
        self.assertEqual(body['wsfunction'],['mod_assign_get_assignments'])
        self.reply(dict(courses=[dict(id=46,assignments=[assignment])]))
        with self.assertRaises(ProviderError):
            source.read(settings,'3')

    def test_moodle_hidden_activities_and_service_failure(self):
        courses = [dict(name='Week',modules=[dict(id=1,name='Reading',description='Chapter 2'),
                                            dict(id=2,name='Private',uservisible=False)])]
        self.reply(dict(userid=9))
        self.reply(courses)
        source,settings = self.connect('moodle',resource='Activities',**self.settings)
        self.reply(courses)
        rows,_ = source.search(settings,'',None)
        self.assertEqual([r['title'] for r in rows],['Reading'])
        self.reply({'errorcode':'denied','message':'private failure detail'})
        with self.assertRaises(ProviderError) as caught:
            source.read(settings,'1')
        self.assertNotIn('private',str(caught.exception))
