"""Additional local-only OAuth accounts. Each entry is a distinct sharing boundary."""
from .google import Contacts, Document, Meet, Messages, Tasks, Uploads
from .graph import Calendar, Notebook, OfficeFile, SharePoint, ToDo


class Service:
    def __init__(self, name, adapter, scopes, guide, *, organization=False):
        self.name = name
        self.adapter = adapter
        self.guide = guide
        self.scopes = scopes.split()
        self.template = 'teams' if organization else 'outlook' if adapter.family == 'MICROSOFT' else 'gmail'
        self.category = 'Google Workspace' if adapter.family == 'GOOGLE' else 'Microsoft 365'

    def config(self, choices):
        prefix, auth, endpoint, _, _ = choices[self.template]
        permissions = (['openid','email'] + ['https://www.googleapis.com/auth/' + s for s in self.scopes]
                       if prefix == 'GOOGLE' else ['offline_access','User.Read'] + self.scopes)
        return prefix, auth, endpoint, permissions, None


SERVICES = {
    'gdocs': Service('Google Docs', Document('document'), 'drive.metadata.readonly documents.readonly',
                     'Find Docs by name in Drive and read text, including tabs and tables. Enable the Drive and Docs APIs.'),
    'gsheets': Service('Google Sheets', Document('spreadsheet'), 'drive.metadata.readonly spreadsheets.readonly',
                       'Search file names in Drive. Read formatted values in A1:Z200 on the first five sheets. Enable the Drive and Sheets APIs.'),
    'gslides': Service('Google Slides', Document('presentation'), 'drive.metadata.readonly presentations.readonly',
                       'Find presentations by name and read slide text in order. Enable the Drive and Slides APIs.'),
    'gcontacts': Service('Google Contacts', Contacts(), 'contacts.readonly',
                         'Search saved contacts a page at a time. Names, emails, phone numbers and organizations come from the People API.'),
    'gtasks': Service('Google Tasks', Tasks(), 'tasks.readonly',
                      'Read task titles, notes, due dates and status. Search one list at a time, including completed tasks.'),
    'gmeet': Service('Google Meet', Meet(), 'meetings.space.readonly',
                     'Search conference records by ID, space or date. Reads show meeting times and space details available to this account.'),
    'gchat': Service('Google Chat', Messages(), 'chat.spaces.readonly chat.messages.readonly',
                     'Read messages in joined spaces. Search checks one page in one space at a time. Workspace policy may require administrator consent.'),
    'youtube': Service('YouTube', Uploads(), 'youtube.readonly',
                       'Search uploads from your channel by title and description, one page at a time. Enable the YouTube Data API v3.'),
    'mscalendar': Service('Outlook Calendar', Calendar(), 'Calendars.Read',
                          'Read the primary calendar. Search event titles, organizers, locations and previews one page at a time. Recurring series appear together.'),
    'sharepoint': Service('SharePoint', SharePoint(), 'Sites.Read.All',
                          'Use a work or school account to search accessible sites and read site descriptions and links. Microsoft may require admin approval.', organization=True),
    'word': Service('Microsoft Word', OfficeFile('docx'), 'Files.Read',
                    'Find .docx files in your OneDrive by name or keyword and read text and tables from documents up to 12 MB.'),
    'excel': Service('Microsoft Excel', OfficeFile('xlsx'), 'Files.Read',
                     'Find .xlsx files in your OneDrive and read stored cell values, up to 12 MB. Hitch never runs formulas or macros.'),
    'powerpoint': Service('Microsoft PowerPoint', OfficeFile('pptx'), 'Files.Read',
                          'Find .pptx files in your OneDrive and read slide text from files up to 12 MB.'),
    'onenote': Service('OneNote', Notebook(), 'Notes.Read',
                       'Search page titles one page of results at a time. Read the text of a selected note without opening external attachments.'),
    'mstodo': Service('Microsoft To Do', ToDo(), 'Tasks.Read',
                      'Read task lists, titles, details, status and due dates. Search one list at a time.'),
}
