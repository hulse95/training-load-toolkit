"""tl connect <service>: set up an API connector in the user's own terminal (credentials go only into the keychain;
an agent never handles them), and --check what a key can reach."""
import json

from trainingload import connectors
from trainingload.cli import term
from trainingload.cli.term import emit_json
from trainingload.platform.errors import ToolkitError


def cmd_connect(p, a, host):
    """Set up an api connector: ask for its app credentials here, approve access in the browser, keep the tokens in
    the keychain. Interactive by design: an agent never handles these values."""
    import getpass
    from trainingload.cli.oauth import Catcher
    con = connectors.get(a.connector)
    ui = term.reporter_for(host)
    if a.disconnect:
        if not hasattr(con, 'disconnect'):
            raise ToolkitError(f'{con.NAME} has nothing to disconnect (its kind is {con.KIND}).')
        con.disconnect()
        ui.ok(f'{con.NAME} disconnected: its credentials are removed from the keychain.')
        if getattr(con, 'KEY_PAGE', None):
            ui.info(f'The key still exists at Garmin until you delete it there: {con.KEY_PAGE}')
        return
    if a.check:
        return connect_check(con, a, host)
    if getattr(con, 'CONNECT_KEY', False):
        return connect_key(con, ui, host)
    if not hasattr(con, 'connect_url'):
        raise ToolkitError(f'{con.NAME} needs no connecting (its kind is {con.KIND}).')
    if not term.interactive():
        raise ToolkitError(f'tl connect {con.KEY} asks for your {con.NAME} app\'s client ID and secret, so it needs your '
                           f'own terminal: run `python3 scripts/tl.py connect {con.KEY}` there.')
    ui.section(f'Connect {con.NAME}')
    if con.KEY == 'strava':
        ui.say('   (Strava lets only subscribers create an API app; without a subscription, use a Strava export.)')
    ui.say(f'   Before you connect: {con.TERMS}')
    ui.say(f'1. In the {con.NAME} page that opens ({con.APP_SETTINGS}), create an API application: any name and')
    ui.say('   website, "Authorization Callback Domain" 127.0.0.1. It then shows a Client ID and Client Secret.')
    host.open_url(con.APP_SETTINGS)
    ui.say('2. Paste them here. The secret is not shown as you type, and both go only into your keychain.')
    client_id = input('   Client ID: ').strip()
    client_secret = getpass.getpass('   Client Secret: ').strip()
    if not client_id.isdigit() or not client_secret:
        raise ToolkitError('That doesn\'t look like a Strava client ID (a number) and secret; nothing saved.')
    state = con.new_state()
    with Catcher('/' + con.KEY) as c:
        url = con.connect_url(client_id, c.redirect_uri, state)
        ui.say('3. Approve access in the browser tab that opens (leave "private activities" ticked).')
        if not host.open_url(url):
            ui.say(f'   Open: {url}')
        with ui.waiting('waiting for your approval', timeout=300):
            got = c.wait(300)
    if not got:
        raise ToolkitError('No approval arrived within 5 minutes; nothing saved. Run tl connect strava again.')
    if got.get('state') != state:
        raise ToolkitError('The approval didn\'t match this request; nothing saved.')
    if 'code' not in got:
        raise ToolkitError(f"Strava access wasn't approved ({got.get('error', 'denied')}); nothing saved.")
    con.finish_connect(client_id, client_secret, got['code'], got.get('scope', ''))
    ui.footer(f'{con.NAME} connected', facts=[('stored', 'client ID, secret and refresh token, in your keychain')],
              next=f'tl pull {con.KEY} (or tl refresh, which now includes {con.NAME})')


def connect_key(con, ui, host):
    """tl connect for a connector that takes a personal API key (Garmin): read it without echo, check it with the
    service, keep it in the keychain."""
    import getpass
    if not term.interactive():
        raise ToolkitError(f'tl connect {con.KEY} asks for your {con.NAME} API key, so it needs your own terminal: '
                           f'run `python3 scripts/tl.py connect {con.KEY}` there.')
    ui.section(f'Connect {con.NAME}')
    ui.say(f'1. In the page that opens ({con.KEY_PAGE}), sign in if asked, choose Create Key, accept the terms and')
    ui.say('   pick an expiry. Garmin shows the key once: copy it (and keep it in your password manager if you like).')
    host.open_url(con.KEY_PAGE)
    ui.say('2. Paste it here. It is not shown as you type, and it goes only into your keychain.')
    key = getpass.getpass('   API key: ').strip()
    choices = '/'.join(str(d) for d in con.EXPIRY_CHOICES)
    days = input(f'3. The expiry you chose, in days ({choices}; Enter to skip): ').strip()
    if days and (not days.isdigit() or int(days) not in con.EXPIRY_CHOICES):
        raise ToolkitError(f'Expected one of {choices} (or Enter); nothing saved.')
    with ui.progress('checking the key with Garmin'):
        con.connect_key(key, int(days) if days else None)
    facts = [('stored', 'the API key, in your keychain (access tokens are never stored)')]
    if days:
        facts.append(('expires', f'in {days} days; tl status warns before'))
    ui.footer(f'{con.NAME} connected', facts=facts,
              next=f'tl pull {con.KEY} (or tl refresh): no browser needed now. tl connect {con.KEY} --check shows '
                   'what Garmin offers the key.')


def connect_check(con, a, host):
    """tl connect <key> --check: which API paths answer, with the field names they return (never values)."""
    if not hasattr(con, 'check'):
        raise ToolkitError(f'{con.NAME} has no --check.')
    results = con.check()
    if a.json:
        emit_json(dict(ok=any(r['status'] == 200 for r in results), connector=con.KEY, paths=results))
        return
    ui = term.reporter_for(host)
    ui.section(f'{con.NAME}: what the key can reach')
    for r in results:
        (ui.ok if r['status'] == 200 else ui.info)(f"{r['name']}: {r['status']}  {r['path']}")
        if r['shape'] is not None:
            ui.detail(json.dumps(r['shape'])[:400], indent=4)
