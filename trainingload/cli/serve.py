"""tl serve, tl mcp and tl tools: the local web app and the assistant tools, as front-ends on the same operations."""
import contextlib, errno, html, json, os, shlex, signal, subprocess, sys, threading

from trainingload.analysis.runs import latest_run
from trainingload.cli.host import TerminalHost, open_file
from trainingload.cli.change import follow_up
from trainingload.cli.connections import Connections
from trainingload.cli.pull import analyse_new_day, from_dashboard, import_from_dashboard
from trainingload.cli.term import emit_json
from trainingload.dashboard import build as dashboard
from trainingload.web import server as web_server
from trainingload.assist import catalogue as assist_catalogue, formats as assist_formats, mcp as assist_mcp
from trainingload.athlete import config
from trainingload.platform import files, paths
from trainingload.platform.errors import DataError
from trainingload.store import extracts


def tl_command():
    """How a client starts tl: (python, [scripts/tl.py]), or the module where the package is installed without it."""
    script = os.path.join(paths.REPO_ROOT, 'scripts', 'tl.py')
    return sys.executable, [script] if os.path.isfile(script) else ['-m', 'trainingload.cli.tl']


def _shell_line(words):
    """A command to paste into a shell, with what needs quoting quoted."""
    return subprocess.list2cmdline(words) if os.name == 'nt' else shlex.join(words)


def _assistant(p, host):
    return assist_catalogue.Assistant(p, follow_up(p, host), may_apply=config.assistant_may_apply(p),
                                      read_documents=config.assistant_may_read_documents(p))


def cmd_mcp(p, a, host):
    """An MCP server on stdin/stdout (ADR 0029). stdout carries only protocol messages."""
    py, args = tl_command()
    if a.print_config:
        root = os.environ.get('TRAININGLOAD_ROOT')   # absolute: the client starts tl mcp from a folder of its own
        env = {'TRAININGLOAD_ROOT': os.path.abspath(os.path.expanduser(root))} if root else {}
        entry = dict(command=py, args=args + ['mcp'], **({'env': env} if env else {}))
        print('Claude Desktop, Cursor, Windsurf and most MCP clients (claude_desktop_config.json, .cursor/mcp.json):')
        print(json.dumps({'mcpServers': {'training-load': entry}}, indent=2))
        print('\nVS Code (.vscode/mcp.json):')
        print(json.dumps({'servers': {'training-load': dict(type='stdio', **entry)}}, indent=2))
        print('\nClaude Code:')
        print('  ' + _shell_line(['claude', 'mcp', 'add', 'training-load', *(f'--env={k}={v}' for k, v in env.items()),
                                 '--', py, *args, 'mcp']))
        print('\nChatGPT and other web apps need a remote (HTTPS) server: not offered, so the data stays on this '
              'computer.')
        return
    real, sys.stdout = sys.stdout, sys.stderr   # anything printed by mistake goes to the log, not the protocol
    err = TerminalHost(out=sys.stderr, open_browser=False, clipboard=False)
    try:
        ai = _assistant(p, err)
        assist_mcp.Server(ai, log=err.say).serve(sys.stdin, real)
    finally:
        sys.stdout = real


def cmd_tools(p, a, host):
    """The assistant tools as definitions for a model's API, or one tool run from a shell (ADR 0029)."""
    if a.action == 'list':
        return emit_json(assist_formats.tools(a.format, config.assistant_may_apply(p), config.assistant_may_read_documents(p)))
    if not a.args:
        raise DataError(f"Which tool? tl tools call <tool> [--args JSON]; tools: {', '.join(assist_catalogue.BY_NAME)}")
    name = a.args[0]
    if name not in assist_catalogue.BY_NAME:
        raise DataError(f"No tool {name!r}; tools: {', '.join(assist_catalogue.BY_NAME)}")
    try:
        args = json.loads(a.call_args or '{}')
    except ValueError as e:
        raise DataError(f'--args: not valid JSON ({e})')
    if not isinstance(args, dict):
        raise DataError(f'--args: a JSON object of the tool\'s arguments, such as \'{{"days": 7}}\', got {a.call_args}')
    err = TerminalHost(out=sys.stderr, open_browser=False, clipboard=False)
    ai = _assistant(p, err)
    result, is_error = ai.call(name, args)
    emit_json(dict(ok=not is_error, tool=name, result=result))
    if is_error:
        sys.exit(1)


def cmd_serve(p, a, host):
    """The dashboard as a local web app (ADR 0028). Runs until Ctrl-C or its window is closed."""
    run = latest_run(p)
    app = web_server.App(p, lambda r: follow_up(p, app.host())(r), log=host.say, on_refresh=lambda web: from_dashboard(p, web),
                         connections=Connections(p), on_import=lambda found, web: import_from_dashboard(p, found, web),
                         import_folder=lambda: extracts.scratch(p, extracts.IMPORTS), on_open=lambda web: analyse_new_day(p, web))
    extracts.sweep_imports(p)
    try:
        srv, port = web_server.make_server(app, a.port)
    except (OSError, OverflowError) as e:
        taken = getattr(e, 'errno', None) == errno.EADDRINUSE or getattr(e, 'winerror', None) == 10013   # Windows says it is forbidden
        if taken and not a.no_open and _reopen(p, a.port):
            return host.say('tl serve is already running: opened its dashboard again.')
        raise DataError(f"Can't serve on port {a.port} ({getattr(e, 'strerror', None) or e}): is tl serve already running? "
                        '--port 0 picks a free one.')
    try:
        dashboard.build(p, run)   # the page this toolkit version draws
        with _stopped_by_closing():
            _serve(p, a, host, srv, app.url(port))
    finally:
        app.incoming.close()
        srv.server_close()


def _reopen(p, port):
    """Open the link of the tl serve already on this port. Its file is there only while one runs."""
    try:
        with open(p.serve_link, encoding='utf-8') as f:
            return f'http://127.0.0.1:{port}/' in f.read() and open_file(p.serve_link)
    except FileNotFoundError:
        return False


@contextlib.contextmanager
def _stopped_by_closing():
    """Closing the terminal window, or a polite kill, stops the server as Ctrl-C does, so its link's file goes too."""
    def stop(signum, frame):
        raise KeyboardInterrupt
    names = [s for s in ('SIGHUP', 'SIGTERM') if hasattr(signal, s)] if threading.current_thread() is threading.main_thread() else []
    before = {s: signal.signal(getattr(signal, s), stop) for s in names}
    try:
        yield
    finally:
        for s, old in before.items():
            signal.signal(getattr(signal, s), old)


def _serve(p, a, host, srv, url):
    host.say(f'Serving the dashboard at {url} (this computer only; the link carries a key for this session). '
             'Ctrl-C stops it.')
    if not a.no_open:
        _open(p, host, url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        host.say('Stopped.')
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(p.serve_link)


def _open(p, host, url):
    """Open the link through a file only this user can read: as a browser's argument, its key would be in the list of
    running programs, which every account on the computer can see."""
    files.write_text(p.serve_link, f'<!doctype html><meta charset="utf-8"><title>tl serve</title>'
                                   f'<meta http-equiv="refresh" content="0;url={html.escape(url)}">'
                                   f'<a href="{html.escape(url)}">Open the dashboard</a>\n')
    if not open_file(p.serve_link):
        host.say('No browser opened: open the link above yourself.')
