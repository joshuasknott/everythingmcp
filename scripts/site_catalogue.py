"""Regenerate the public, read-only site directory from reviewed product metadata.

Run python scripts/site_catalogue.py after changing provider descriptions. This
export never invokes discovery, opens an installation or reads client settings.
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from everythingmcp import agents, clients, oauth, sources
from everythingmcp.office import SERVICES

SITE = ROOT / 'marketing'
OUTPUT = SITE / 'connections.json'

APP_NOTES = {
    'codex':'Keep your current Codex profile. Add the Hitch endpoint once for the desktop app or CLI. Authorise this client in Hitch, then start a fresh conversation.',
    'claude':'Connect Claude Code as a client. Check the project or user settings you want, then open /mcp and sign in to Hitch.',
    'cursor':'Add Hitch to your user MCP servers. Open Cursor’s MCP settings, sign in and review the requested access.',
    'devin':'Use the local Devin CLI as the client. Add the Hitch server to user settings and sign in before requesting work.',
    'antigravity':'Review the user MCP configuration in Antigravity. Add the server once, then follow the client’s authentication instructions.',
    'copilot':'Choose the Copilot Global profile for VS Code with GitHub Copilot. Compatible Copilot sessions on this computer can share that setting.',
    'vscode':'Use the Local profile only for the older VS Code harness. Choose VS Code · Copilot for Copilot Global.',
    'windsurf':'Use the local launcher for Windsurf Cascade on Windows or macOS. Refresh the client’s MCP settings after sign-in.',
    'zed':'Add the HTTP server to Zed’s user settings. Verify sign-in and the server status in the Agent panel.',
    'jetbrains':'Review the shared JetBrains Air user file. Reload the MCP servers in Air. Compatible Air agents may use the same setting.',
    'junie':'Use Junie’s own user file. Run /mcp in the Junie CLI to check the connection.',
    'claude_desktop':'On Windows or macOS, sign in through the local stdio launcher. Quit Claude Desktop completely and reopen it.',
    'opencode':'Hitch preserves the existing v1 settings format or uses the v2 layout for a new configuration. Check /mcps to sign in.',
    'gemini':'Use the CLI’s user settings. Check /mcp list and use /mcp auth hitch when prompted.',
}
ACCOUNT_NOTES = {
    **oauth.GUIDES,
    'gmail':'Search threads and read messages. Restrict a grant to specific label IDs. Add each mailbox separately. Sending requires live writes, a reply grant and owner approval.',
    'outlook':'Sign in separately for each Microsoft mailbox. Limit a grant by folder ID. Reply proposals use the receiving account and require live writes and owner approval.',
    'github':'Search issues using a GitHub sign-in or limited token. Restrict access by owner and repository. A proposed comment needs live writes and owner approval.',
    'gcalendar':'Search and read events from the connected calendar. Add a separate profile for each Google identity.',
    'gdrive':'Search files, read supported text and open source links. A folder limit includes direct children only.',
}
ALIASES = {
    'gmail':'Google mail inbox email', 'outlook':'Microsoft mail inbox email',
    'gcalendar':'events', 'teams':'Microsoft chat', 'onedrive':'Microsoft drive',
    'github':'repository issues code', 'gdrive':'documents files',
    'copilot':'GitHub Copilot visual studio code', 'vscode':'visual studio code',
    'brightspace':'university courses', 'local_files':'folder Markdown text',
    'postgresql':'postgres', 's3':'AWS', 'mscalendar':'Microsoft',
    'codex':'OpenAI desktop', 'claude':'Anthropic', 'claude_desktop':'Anthropic',
    'anthropic':'Anthropic', 'openai':'API', 'local_chat':'llama.cpp',
    'acp':'ACP', 'a2a':'Agent2Agent', 'docker_acp':'agent container',
}
LOGOS = {
    'gcalendar':'calendar', 'gdrive':'drive', 'copilot':'github-copilot',
    'claude_desktop':'claude', 'anthropic':'claude', 'xai':'grok',
}


def entry(group, name, mode, note, guide, key='', *, aliases='', logo=''):
    image = logo or LOGOS.get(key, key)
    data = dict(group=group, name=name, mode=mode, note=note, guide=guide)
    if keywords := ' '.join(filter(None,[ALIASES.get(key),aliases])):
        data['keywords'] = keywords
    if image and (SITE/'assets'/(image + '.svg')).is_file():
        data['icon'] = image
    return data


def accounts():
    for key, name, _, _ in oauth.PROVIDER_META:
        yield entry('account',name,'Built-in account',ACCOUNT_NOTES[key],'connect',key)
    for key, service in SERVICES.items():
        yield entry('account',service.name,'Office account',service.guide,'office',key)
    for item in sources.catalogue():
        yield entry('account',item['name'],'Built-in account',item['guide'],'sources',item['id'],
                    aliases=item['category'])
    yield entry('account','Event inbox','Local account',
                'Receive signed JSON from a program on this computer. Flag matching arrivals for review and limit retention. Delivery cannot launch tasks.',
                'events', aliases='webhook trigger alerts background')
    yield entry('account','Tool mapping','Mapped account',
                'Turn an eligible read-only MCP or API tool into a searchable account. The app needs both the account and the corresponding pre-authorised tools.',
                'mapping', aliases='MCP OpenAPI custom account')


def apps():
    for key, (name, *_rest) in clients.ALL_CLIENTS.items():
        if key=='codex':
            name = 'Codex'
        yield entry('app',name,'Local app',APP_NOTES[key],'add-harness',key)
    yield entry('app','JetBrains AI Assistant','Manual setup',
                'Add the JSON snippet to Model Context Protocol under Tools → AI Assistant in the intended IDE.',
                'add-harness',aliases='IntelliJ IDEA PyCharm')
    yield entry('app','T3 Code','Underlying agent',
                'Choose the agent used by T3 Code. Set up Hitch in that client’s own MCP settings. Access follows the agent’s selected profile.',
                'add-harness',logo='t3-code')
    for name in ('ChatGPT', 'Claude on the web'):
        yield entry('app',name,'Hosted client',
                    'A cloud-hosted client cannot use your computer’s loopback address. It needs a separate authorised HTTPS service with OAuth and a compatible plan.',
                    'hosted', aliases='cloud remote MCP',logo='claude' if name.startswith('Claude') else '')


def profiles():
    for key, name, launch in (
        ('codex','Codex','a compatible codex-acp adapter'),
        ('claude','Claude Code','a compatible claude-agent-acp adapter'),
        ('devin','Devin','the Devin CLI in ACP mode'),
        ('antigravity','Antigravity','the Antigravity CLI in ACP mode'),
    ):
        note = f'Ask {name} for help from another app through {launch}. Choose a dedicated sign-in and working folder. Check its available models before sharing.'
        yield entry('agent',name,'ACP agent',note,'agents',key,aliases='delegate')
    for item in agents.CATALOG:
        key = item['kind']
        mode, guide = {
            'acp':('ACP agent','agents'), 'docker_acp':('Offline agent','agents'),
            'a2a':('Remote agent','remote-agents')
        }.get(key, ('Local model' if key=='local_chat' or 'port' in item else 'Model API','providers'))
        yield entry('agent',item['name'],mode,item['guide'],guide,key)


def tools():
    for name, mode, note, guide, aliases in (
        ('MCP server','Hosted or local','Use an HTTPS or loopback Streamable HTTP endpoint, or a trusted local stdio server. Check the source and review each tool before sharing.','tools','HTTP OAuth stdio'),
        ('Local command','Local program','Describe the input schema for a trusted executable. Hitch sends JSON through standard input and reads the program’s output.','tools','script python'),
        ('MCP and ACP registries','Public directories','Review a listing and the exact package version, URL or launch command. A listing does not verify a publisher.','library','directory discovery install'),
        ('Agent skill','Local file','Import a SKILL.md file as a private copy of its instructions. Hitch does not run nearby scripts or follow external references.','files','instructions SKILL.md skills markdown'),
        ('MCP desktop extension','Local package','Inspect a supported .mcpb or .dxt archive. Check the source, runtime and digest before allowing third-party code to launch.','files','MCPB DXT plugins bundle'),
        ('Plugin manifest','Local file','Select a file or paste the JSON settings for one HTTP server, stdio command or local tool. Review all fields before connecting.','tools','JSON'),
        ('OpenAPI','API definition','Import a supported OpenAPI 3 description. Select just the operations you need and verify the service address. Non-GET calls require review.','builder','REST YAML JSON'),
        ('API builder','One operation','Describe an individual HTTP operation and its inputs. Use a dedicated credential and share only the resulting tool.','builder','custom REST'),
        ('Outgoing webhook','Reviewed POST','Send a JSON body to a fixed destination. Review each request in Hitch before dispatch. For incoming messages, use an event inbox.','builder','send HTTP automation'),
        ('Import from another app','Local discovery','Find supported client configurations, local agents, skills and desktop extensions. Review one draft at a time and supply omitted credentials yourself.','import','MCP TOML JSONC'),
        ('Transfer setup','Encrypted file','Move selected settings to another installation with a passphrase. Secrets need a separate selection. App grants and task histories stay behind.','transfer','portable export import move computer'),
    ):
        yield entry('tool',name,mode,note,guide,aliases=aliases)


def recipes():
    from everythingmcp import presets
    descriptions = {'http':('Hosted MCP recipe','library'), 'stdio':('Local MCP recipe','library'),
                    'api':('API recipe','builder'), 'account':('Account setup','sources')}
    for preset in presets.definitions():
        mode, guide = descriptions[preset['kind']]
        text = preset['guide'].replace('this callback', 'the callback shown in Hitch')
        yield entry('recipe',preset['name'],mode,text,guide,aliases=preset['group'],
                    logo='browser' if preset['name']=='Playwright' else preset['name'].lower().split()[0])


def catalogue():
    return [*apps(), *accounts(), *profiles(), *tools(), *recipes()]


def render():
    rows = [json.dumps(row,ensure_ascii=False,allow_nan=False) for row in catalogue()]
    return '[\n  ' + ',\n  '.join(rows) + '\n]\n'


if __name__ == '__main__':
    OUTPUT.write_text(render(),encoding='utf-8',newline='\n')
