"""tl serve, tl mcp and tl tools: the local web app and the assistant tools, as front-ends on the same operations."""
import json, os, sys

from trainingload.analysis.runs import latest_run
from trainingload.cli.host import TerminalHost
from trainingload.cli.change import follow_up
from trainingload.cli.term import emit_json
from trainingload.dashboard import build as dashboard
from trainingload.web import server as web_server
from trainingload.assist import catalogue as assist_catalogue, formats as assist_formats, mcp as assist_mcp
from trainingload.platform import config
from trainingload.platform.errors import DataError


def tl_command():
    """How a client starts tl: (python, [scripts/tl.py])."""
    import trainingload
    return sys.executable, [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(trainingload.__file__))),
                                         'scripts', 'tl.py')]


def cmd_mcp(p, a, host):
    """An MCP server on stdin/stdout (ADR 0029). stdout carries only protocol messages."""
    py, args = tl_command()
    if a.print_config:
        env = {'TRAININGLOAD_ROOT': os.environ['TRAININGLOAD_ROOT']} if os.environ.get('TRAININGLOAD_ROOT') else {}
        entry = dict(command=py, args=args + ['mcp'], **({'env': env} if env else {}))
        print('Claude Desktop, Cursor, Windsurf and most MCP clients (claude_desktop_config.json, .cursor/mcp.json):')
        print(json.dumps({'mcpServers': {'training-load': entry}}, indent=2))
        print('\nVS Code (.vscode/mcp.json):')
        print(json.dumps({'servers': {'training-load': dict(type='stdio', **entry)}}, indent=2))
        print('\nClaude Code:')
        print(f"  claude mcp add training-load -- {py} {' '.join(args)} mcp")
        print('\nChatGPT and other web apps need a remote (HTTPS) server: not offered, so the data stays on this '
              'computer.')
        return
    real, sys.stdout = sys.stdout, sys.stderr   # anything printed by mistake goes to the log, not the protocol
    err = TerminalHost(out=sys.stderr, open_browser=False, clipboard=False)
    try:
        ai = assist_catalogue.Assistant(p, follow_up(p, err), may_apply=config.assistant_may_apply(p))
        assist_mcp.Server(ai, log=err.say).serve(sys.stdin, real)
    finally:
        sys.stdout = real


def cmd_tools(p, a, host):
    """The assistant tools as definitions for a model's API, or one tool run from a shell (ADR 0029)."""
    if a.action == 'list':
        return emit_json(assist_formats.tools(a.format, config.assistant_may_apply(p)))
    if not a.args:
        raise DataError(f"Which tool? tl tools call <tool> [--args JSON]; tools: {', '.join(assist_catalogue.BY_NAME)}")
    name = a.args[0]
    if name not in assist_catalogue.BY_NAME:
        raise DataError(f"No tool {name!r}; tools: {', '.join(assist_catalogue.BY_NAME)}")
    try:
        args = json.loads(a.call_args or '{}')
    except ValueError as e:
        raise DataError(f'--args: not valid JSON ({e})')
    err = TerminalHost(out=sys.stderr, open_browser=False, clipboard=False)
    ai = assist_catalogue.Assistant(p, follow_up(p, err), may_apply=config.assistant_may_apply(p))
    result, is_error = ai.call(name, args)
    emit_json(dict(ok=not is_error, tool=name, result=result))
    if is_error:
        sys.exit(1)


def cmd_serve(p, a, host):
    """The dashboard as a local web app (ADR 0028). Runs until Ctrl-C."""
    run = latest_run(p)
    dashboard.build(p, run)   # the page this toolkit version draws

    app = web_server.App(p, follow_up(p, host), log=host.say)
    srv, port = web_server.make_server(app, a.port)
    url = app.url(port)
    host.say(f'Serving the dashboard at {url} (this computer only; the link carries a key for this session). '
             'Ctrl-C stops it.')
    if not a.no_open:
        host.open_url(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        host.say('Stopped.')
    finally:
        srv.server_close()
