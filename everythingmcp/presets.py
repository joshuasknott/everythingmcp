"""Local setup recipes. Listing these never calls a service, downloads code or saves access."""
from copy import deepcopy

from . import directories
from .programs import Programs
from .tool_oauth import ZOOM_MCP


def _remote(name, group, url, docs, guide, **options):
    return dict(name=name, kind='http', group=group, url=url, docs=docs, guide=guide,
                oauth=options.pop('oauth', True), **options)


HTTP = [
    _remote('Figma', 'Design', 'https://mcp.figma.com/mcp',
            'https://developers.figma.com/docs/figma-mcp-server/remote-server-installation/',
            'Use a Figma account with access to the design. Review file and write tools separately. Plan limits apply.'),
    _remote('Canva', 'Design', 'https://mcp.canva.com/mcp',
            'https://mcp.canva.com/.well-known/oauth-protected-resource',
            'Connect through Canva’s hosted service. Check the team at sign-in and review the tools it offers your account.'),
    _remote('Framer', 'Design', 'https://mcp.framer.com/mcp', 'https://www.framer.com/mcp/',
            'Connect the Framer account for your project. Review any editing or publishing tools before sharing.'),
    _remote('Vercel', 'Hosting', 'https://mcp.vercel.com',
            'https://vercel.com/docs/agent-resources/vercel-mcp',
            'Choose your Vercel team at sign-in. Check permissions separately for project search, logs and deployment.'),
    _remote('Netlify', 'Hosting', 'https://mcp.netlify.com/mcp',
            'https://docs.netlify.com/build/build-with-ai/agent-setup-guides/agent-setup-overview/',
            'Use your Netlify login. Project and deployment tools may reach multiple sites. Review their scope first.'),
    _remote('Cloudflare', 'Hosting', 'https://mcp.cloudflare.com/mcp',
            'https://developers.cloudflare.com/agents/tools/codemode/mcp/',
            'Limit OAuth to the intended accounts. Code Mode can run API requests with those permissions. Keep execution on Ask.'),
    _remote('Railway', 'Hosting', 'https://mcp.railway.com',
            'https://docs.railway.com/ai/mcp-server',
            'Check the workspace and authorize only the operations you need. Deployments and environment changes can incur charges.'),
    _remote('Supabase', 'Databases', 'https://mcp.supabase.com/mcp',
            'https://supabase.com/docs/guides/ai-tools/mcp',
            'The hosted endpoint can cover every project you authorize. For one read-only development project, choose Supabase · local instead.'),
    _remote('Postman', 'Development', 'https://mcp.postman.com/minimal',
            'https://learning.postman.com/docs/reference/postman-api/postman-mcp-server/postman-mcp-remote-server',
            'Start with Postman’s minimal tool set. Keep secrets out of collections shared with agents.'),
    _remote('Sentry', 'Development', 'https://mcp.sentry.dev/mcp', 'https://mcp.sentry.dev/',
            'Review access to your organizations. Error reports can contain personal data and request contents.'),
    _remote('monday.com', 'Projects', 'https://mcp.monday.com/mcp',
            'https://developer.monday.com/api-reference/docs/compatible-mcp-clients',
            'Connect the right workspace. Check board permissions before sharing tools that create or change items.'),
    _remote('ClickUp', 'Projects', 'https://mcp.clickup.com/mcp',
            'https://developer.clickup.com/docs/connect-an-ai-assistant-to-clickups-mcp-server',
            'Choose your workspace. ClickUp may require an approved client or administrator approval before sign-in.'),
    _remote('Zoom', 'Conversations', ZOOM_MCP, 'https://developers.zoom.us/docs/mcp/faqs/',
            'Use a registered Zoom app with this callback and the meeting search scope. For meeting metadata only, choose Zoom meetings under Accounts.',
            registeredClient=True, scopes='meeting:read:search'),
    _remote('Intercom', 'Support', 'https://mcp.intercom.com/mcp',
            'https://developers.intercom.com/docs/guides/mcp',
            'Connect a workspace where you can install the integration. Review which conversations and customer details you can share.'),
    _remote('HubSpot', 'Business', 'https://mcp.hubspot.com', 'https://developers.hubspot.com/ai-tools/mcp',
            'Register a HubSpot developer app for the remote MCP server. Enter its client ID and secret under OAuth settings. Match the callback shown there.',
            registeredClient=True),
    _remote('Salesforce', 'Business', 'https://api.salesforce.com/platform/mcp/v1/platform/sobject-all',
            'https://developer.salesforce.com/docs/platform/hosted-mcp-servers/guide/server-urls.html',
            'Use an org with hosted MCP enabled. This endpoint covers multiple record types. Review object permissions and keep changes on Ask.'),
    _remote('Shopify · Shop', 'Business', 'https://mcp.shop.com/', 'https://shopify.dev/docs/agents/shop-mcp',
            'Find products through the public Shop catalogue. No store admin access. This uses the July 2026 MCP protocol.',
            oauth=False, modern=True),
    _remote('Make', 'Automation', 'https://mcp.make.com',
            'https://developers.make.com/mcp-server/connect-using-oauth',
            'Select the organization and allowed scenarios. Executing scenarios may trigger downstream actions or use credits.'),
    _remote('Pipedream', 'Automation', 'https://mcp.pipedream.net/v2',
            'https://mcp.pipedream.com/configuration',
            'Check OAuth discovery first. If the issuer is unavailable, retry from Tools later. Use a dedicated project and review billable actions.',
            warning='Sign-in availability unverified'),
    _remote('Zapier', 'Automation', 'https://mcp.zapier.com/api/v1/connect',
            'https://docs.zapier.com/mcp/quickstart',
            'Choose which Zapier actions to expose. Keep actions on Ask when they can run a Zap or use task credits.'),
    _remote('n8n', 'Automation', '', 'https://docs.n8n.io/advanced-ai/accessing-n8n-mcp-server/',
            'Expose only selected workflows. Copy your public Server URL from Instance-level MCP → Connect a client. It ends in /mcp-server/http.',
            field='n8n server URL', example='https://instance.example.org/mcp-server/http'),
]


def _package(name, group, package, docs, guide, args=(), *, runner='npx', env=(), field='', example=''):
    return dict(name=name, kind='stdio', group=group, package=package, runner=runner,
                docs=docs, guide=guide, args=list(args), envKeys=list(env), field=field, example=example)


# A literal $input is replaced with one validated argument, never through a shell.
PACKAGES = [
    _package('Playwright', 'Browser', '@playwright/mcp@0.0.87', 'https://github.com/microsoft/playwright-mcp',
             'Start a separate, temporary headless browser. Choose only the actions your apps need. The browser can access the network.',
             ('--isolated', '--headless')),
    _package('Filesystem', 'Files', '@modelcontextprotocol/server-filesystem@2.4.3',
             'https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem',
             'Choose a dedicated folder for the server. It also offers writes. For reading text only, use Local files under Accounts.',
             ('$input',), field='Absolute folder path', example='Folder shared with this server'),
    _package('Azure DevOps', 'Development', '@azure-devops/mcp@2.11.1',
             'https://github.com/microsoft/azure-devops-mcp/blob/main/docs/GETTINGSTARTED.md',
             'Use a read-only token for one organization. Set PERSONAL_ACCESS_TOKEN to the Base64 encoding of email:token. Keep the value private.',
             ('$input', '--authentication', 'pat'), env=('PERSONAL_ACCESS_TOKEN',),
             field='Organization', example='Organization name only'),
    _package('Supabase · local', 'Databases', '@supabase/mcp-server-supabase@0.21.0',
             'https://github.com/supabase-community/supabase-mcp',
             'Run in read-only mode for one development project. Enter a dedicated access token under Working folder and environment.',
             ('--read-only', '--project-ref', '$input'), env=('SUPABASE_ACCESS_TOKEN',),
             field='Project reference', example='Reference from Project Settings'),
    _package('Firebase', 'Hosting', 'firebase-tools@15.40.0',
             'https://firebase.google.com/docs/ai-assistance/mcp-server',
             'Start with core tools in one local project folder. Use a least-privileged service account. Supply the absolute JSON credential path in the environment.',
             ('mcp', '--only', 'core', '--dir', '$input'), env=('GOOGLE_APPLICATION_CREDENTIALS',),
             field='Absolute folder path', example='Firebase project folder'),
    _package('Convex', 'Hosting', 'convex@1.51.2', 'https://docs.convex.dev/cli/reference/mcp',
             'Choose a single development project with its own deployment credentials. Keep database edits and function execution on Ask.',
             ('mcp', 'start', '--project-dir', '$input'), field='Absolute folder path', example='Convex project folder'),
    _package('Adobe Express Developer', 'Design', '@adobe/express-developer-mcp@1.0.0',
             'https://developer.adobe.com/express/add-ons/docs/guides/getting-started/local-development/mcp-server',
             'Use Adobe’s developer tools for building Express add-ons. This connection does not open your Creative Cloud design library.'),
    _package('Docker MCP Gateway', 'Development', 'Docker Desktop', 'https://docs.docker.com/ai/mcp-catalog-and-toolkit/cli/',
             'Use a dedicated MCP Toolkit profile. Point DOCKER_CONFIG at its configuration directory. Review every server in the profile before starting.',
             ('mcp', 'gateway', 'run', '--profile', '$input'), runner='docker', env=('DOCKER_CONFIG',),
             field='Gateway profile', example='Profile ID'),
    _package('AWS', 'Hosting', 'mcp-proxy-for-aws-cli==2.0.1',
             'https://docs.aws.amazon.com/agent-toolkit/latest/userguide/getting-started-aws-mcp-server.html',
             'Use a dedicated read-only profile and credentials file containing only that identity. Set AWS_PROFILE and the absolute AWS_SHARED_CREDENTIALS_FILE path. This proxy signs requests to us-east-1.',
             ('https://aws-mcp.us-east-1.api.aws/mcp',), runner='uvx', env=('AWS_PROFILE', 'AWS_SHARED_CREDENTIALS_FILE')),
]


def _account(name, provider, group, docs, guide, **settings):
    return dict(name=name, kind='account', group=group, provider=provider,
                docs=docs, guide=guide, settings=settings)


ALIASES = [
    _account('Obsidian', 'local_files', 'Files', 'https://help.obsidian.md/Files+and+folders/Manage+vaults',
             'Select a local folder of Markdown notes. This reads supported text files within the folder limit. Plugins, databases and the Obsidian sync service stay separate.'),
    _account('iCloud Mail', 'imap', 'Mail and calendar', 'https://support.apple.com/en-gb/102525',
             'Use your iCloud email address and an app-specific password. The IMAP connection reads one mailbox over TLS.',
             host='imap.mail.me.com', folder='INBOX'),
    _account('iCloud Calendar', 'caldav', 'Mail and calendar', 'https://support.apple.com/en-us/102654',
             'Requires an app-specific password and the HTTPS collection address from your CalDAV client. No automatic iCloud discovery or public calendar links.'),
    _account('iCloud Contacts', 'carddav', 'Mail and calendar', 'https://support.apple.com/en-us/102654',
             'Requires an app-specific password and a full CardDAV address book collection URL. Use only when your account permits password-based DAV access.'),
]


def _telegram():
    paths = {}
    for method, summary in (('getMe', 'Check the connected bot identity'),
                            ('getChat', 'Inspect a known chat accessible to the bot'),
                            ('getChatMemberCount', 'Count members in a known chat')):
        inputs = [] if method == 'getMe' else [
            dict(name='chat_id', required=True, schema={'type':'string'}, **{'in':'query'})]
        paths['/' + method] = {'get': dict(operationId=method, summary=summary, parameters=inputs,
                                           responses={'200': {'description':'Bot API response'}})}
    return dict(name='Telegram Bot', kind='api', group='Conversations', docs='https://core.telegram.org/bots/api',
                guide='Check a bot or look up a known chat and its member count. No inbox history or message sending. Telegram requires the bot token in the request path.',
                auth=dict(type='telegram'), spec=dict(openapi='3.0.3', info=dict(title='Telegram Bot', version='1'),
                    servers=[dict(url='https://api.telegram.org')], paths=paths))


def definitions():
    """No local paths or owner state. Also used by the public setup guide."""
    return deepcopy([*HTTP, *PACKAGES, *ALIASES, _telegram()])


def catalogue(runtime):
    if runtime.store.demo or not runtime.store.local_extensions:
        raise ValueError('Open your local Hitch service to browse setup recipes.')
    runners = directories._runners()
    docker = Programs().native('docker')
    result = definitions()
    for item in result:
        if item['kind'] != 'stdio':
            continue
        runner = item['runner']
        if runner == 'docker':
            if docker:
                item['command'] = str(docker)
            else:
                item['missing'] = 'Install Docker Desktop with MCP Toolkit to use this gateway.'
            continue
        name, version = item['package'].rsplit('@' if runner == 'npx' else '==', 1)
        prepared = directories._package(runners, runner, name, version, [], item['envKeys'])
        if 'command' in prepared:
            item.update(command=prepared['command'], args=[*prepared['args'], *item['args']])
        else:
            item['missing'] = ('Install Node.js with npm to use this package.' if runner == 'npx'
                               else 'Install uv with uvx and Python 3.11 or newer to use this package.')
    return dict(recipes=result)
