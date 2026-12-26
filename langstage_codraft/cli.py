"""``langstage-codraft`` command line.

    langstage-codraft run [--agent path.py:graph | --model provider:model | --demo]
    langstage-codraft check [--live]
    langstage-codraft new "Title" [--template report]
    langstage-codraft import draft.md [--title T] [--template paper] [--theme modern]
    langstage-codraft list
    langstage-codraft export DOC_ID --format pdf -o out.pdf   (no server needed)
    langstage-codraft install-browser
"""
from __future__ import annotations

import json
import os
import sys
import webbrowser
from pathlib import Path

import click
from langstage_core.console import safe_print as _echo  # cp1252-safe output (gh #5)

from . import __version__
from .config import CodraftConfig


def _cfg(**overrides) -> CodraftConfig:
    return CodraftConfig.resolve(overrides=overrides)


def _ok(msg: str) -> None:
    _echo(f"[ ok ] {msg}")


def _warn(msg: str) -> None:
    _echo(f"[warn] {msg}")



def _is_missing_document(response: object, doc_id: str) -> bool:
    """Whether an export's 404 means the document itself doesn't exist (gh #68).

    The route also answers 404 for an unknown ``since`` checkpoint, and that one must
    not be reported as a missing document.
    """
    from langstage_codraft.standalone import _detail

    detail = _detail(response).strip().strip("'\"")
    return detail in ("", "Not Found") or detail == f"document {doc_id} not found"

def _fail(msg: str) -> None:
    _echo(f"[fail] {msg}")


@click.group(invoke_without_command=True)
@click.version_option(__version__, prog_name="langstage-codraft")
@click.pass_context
def main(ctx: click.Context) -> None:
    """Codraft: the document stage for your LangGraph agent."""
    if ctx.invoked_subcommand is None:
        _echo(ctx.get_help())


_agent_opts = [
    click.option("-a", "--agent", "agent_spec", help="Agent spec, e.g. my_agent.py:graph (a graph or a factory)."),
    click.option("-m", "--model", help="Model for the default agent, e.g. openrouter:anthropic/claude-haiku-5.5."),
    click.option("--demo", is_flag=True, default=None, help="Run the keyless scripted demo co-author."),
    click.option("--data-dir", type=click.Path(path_type=Path), help="Where documents, uploads and checkpoints live."),
]


def _with_agent_opts(f):
    for opt in reversed(_agent_opts):
        f = opt(f)
    return f


@main.command()
@_with_agent_opts
@click.option("--host", help="Bind address (default localhost).")
@click.option("-p", "--port", type=int, help="Port (default 8060).")
@click.option("--approval", type=click.Choice(["required", "auto"]), help="Default approval mode for new documents.")
@click.option("--no-browser", is_flag=True, help="Don't open a browser tab.")
@click.option("--show-config", is_flag=True, help="Print the resolved config and exit.")
def run(agent_spec, model, demo, data_dir, host, port, approval, no_browser, show_config) -> None:
    """Start the Codraft web app."""
    cfg = _cfg(agent_spec=agent_spec, model=model, demo=demo, data_dir=data_dir, host=host, port=port,
               approval=approval)
    if show_config:
        _echo(cfg.describe())
        return
    from .agent import resolve
    from .server import create_app

    try:
        graph, info = resolve(cfg)
    except Exception as exc:  # noqa: BLE001
        _fail(f"could not load the agent: {type(exc).__name__}: {exc}")
        sys.exit(2)
    if graph is None:
        _warn(info.get("hint", "no agent configured; the editor works, chat is disabled"))
    elif info.get("missing_tools"):
        _warn(f"agent {info['label']} lacks codraft tools ({len(info['missing_tools'])} missing); it can chat "
              "but cannot edit the document. Add CodraftMiddleware() or export a factory(tools, middleware).")
    app = create_app(cfg, graph, info, host_guard=True)
    url = f"http://{cfg.host}:{cfg.port}"
    _echo(f"Codraft {__version__}  agent: {info.get('label')}  data: {Path(cfg.data_dir).resolve()}")
    _echo(f"Open {url}")
    if not no_browser:
        import threading

        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    import uvicorn

    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="warning")


@main.command()
@_with_agent_opts
@click.option("--live", is_flag=True, help="Also run one real agent turn (costs a model call).")
@click.option("--json", "as_json", is_flag=True, help="Machine-readable output.")
def check(agent_spec, model, demo, data_dir, live, as_json) -> None:
    """Preflight: agent, tools, browser for export/vision, and (with --live) one real turn."""
    cfg = _cfg(agent_spec=agent_spec, model=model, demo=demo, data_dir=data_dir)
    from .agent import resolve

    report: dict = {"version": __version__, "checks": []}

    def add(name: str, ok: bool | None, detail: str) -> None:
        report["checks"].append({"name": name, "ok": ok, "detail": detail})

    graph = None
    try:
        graph, info = resolve(cfg)
        if graph is None:
            add("agent", False, info.get("hint", "no agent"))
        else:
            add("agent", True, f"{info['kind']}: {info['label']}")
            missing = info.get("missing_tools") or []
            add("tools", not missing, "all codraft tools present" if not missing
                else f"missing {', '.join(missing)} (add CodraftMiddleware() or use a factory)")
            add("checkpointer", True, "compiled-in" if getattr(graph, "checkpointer", None)
                else "none compiled in; the server attaches a durable SQLite one")
            if info["kind"] == "default":  # the built-in co-author's research tools
                if info.get("web_search"):
                    add("search", True, "web_search available (ddgs)")
                else:
                    add("search", None, "no web search: the ddgs package is not installed, so the agent has no "
                        'web_search tool and is told not to guess URLs (pip install "langstage-codraft[search]")')
                add("images", True if info.get("image_generation") else None,
                    "generate_image available (OpenRouter image model)" if info.get("image_generation")
                    else "generate_image is off: it needs OPENROUTER_API_KEY and either an openrouter: model or "
                         "LANGSTAGE_CODRAFT_IMAGE_MODEL; the agent draws SVG figures instead")
    except Exception as exc:  # noqa: BLE001
        add("agent", False, f"{type(exc).__name__}: {exc}")

    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch()
            b.close()
        add("browser", True, "Chromium available for export and view_pages")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).splitlines()[0][:160]
        add("browser", None, f"not available ({msg}); run: langstage-codraft install-browser")

    if cfg.templates_dir:
        from . import templates as tpl

        tpl.configure(cfg.templates_dir)
        if not Path(cfg.templates_dir).is_dir():
            add("templates", None, f"templates_dir {cfg.templates_dir} is not a directory")
        else:
            skipped = tpl.skipped_templates()
            n = len(tpl.all_templates()) - len(tpl.BUILTIN_TEMPLATES)
            if not skipped:
                add("templates", True, f"{n} from {cfg.templates_dir}")
            for _, (path, why) in skipped.items():
                add("templates", None, f"{path} skipped: {why}")

    from . import themes
    from .config import codraft_toml_table
    from .server import house_issues

    table = codraft_toml_table()
    themes.configure(table.get("themes") if isinstance(table.get("themes"), dict) else None,
                     table.get("allowed_themes"), cfg.default_theme)
    for why in themes.theme_issues():  # gh #41: a theme value the exports would choke on
        add("themes", None, why)
    for why in house_issues():  # gh #30: a doc_defaults setting no document could use
        add("doc-defaults", None, why)
    from .config import is_css_path

    if is_css_path(cfg.custom_css) and not Path(cfg.custom_css.strip()).expanduser().is_file():
        add("custom-css", None, f"custom_css file not found: {cfg.custom_css.strip()} (the editor gets no custom CSS)")

    static = Path(__file__).parent / "static" / "index.html"
    add("web-ui", static.is_file(), "bundled" if static.is_file() else "not built (cd frontend && npm run build)")

    if live and graph is not None:
        from langstage_core.agui import verify

        from .store import Store, set_store

        tmp = Path(cfg.data_dir) / "check"
        store = Store(tmp / "check.db")
        set_store(store)
        doc = store.create_document("check", {})
        res = verify(graph, message="Call get_document, then say OK.", thread_id=doc["id"])
        add("live-turn", bool(res.ok), res.reason)

    ok = all(c["ok"] is not False for c in report["checks"])
    report["ok"] = ok
    if as_json:
        _echo(json.dumps(report, indent=2))
    else:
        for c in report["checks"]:
            (_ok if c["ok"] else _warn if c["ok"] is None else _fail)(f"{c['name']}: {c['detail']}")
    sys.exit(0 if ok else 1)


@main.command("list")
@click.option("--data-dir", type=click.Path(path_type=Path))
@click.option("--json", "as_json", is_flag=True)
def list_docs(data_dir, as_json) -> None:
    """List documents in the data directory."""
    from .store import Store

    cfg = _cfg(data_dir=data_dir)
    docs = Store(Path(cfg.data_dir) / "codraft.db").list_documents()
    if as_json:
        _echo(json.dumps(docs, indent=2))
        return
    if not docs:
        _echo("No documents yet.")
    for d in docs:
        _echo(f"{d['id']}  {d['title']}  ({d['n_blocks']} blocks)")


@main.command()
@click.argument("title")
@click.option("--template", default="blank", help="Template id (see the new-document dialog).")
@click.option("--data-dir", type=click.Path(path_type=Path))
def new(title, template, data_dir) -> None:
    """Create a document from a template, exactly as the editor's New document does."""
    from . import templates as tpl
    from . import themes
    from .config import codraft_toml_table
    from .server import house_defaults, new_document
    from .store import Invalid, Store

    cfg = _cfg(data_dir=data_dir)
    table = codraft_toml_table()
    themes.configure(table.get("themes") if isinstance(table.get("themes"), dict) else None,
                     table.get("allowed_themes"), cfg.default_theme)
    tpl.configure(cfg.templates_dir)
    t = tpl.all_templates().get(template)
    if t is None:
        _fail(tpl.unknown_template_message(template))
        sys.exit(2)
    store = Store(Path(cfg.data_dir) / "codraft.db")
    try:
        doc = store.create_document(*new_document(cfg, house_defaults(), template, t, title))
    except Invalid as exc:  # a one-line reason, not a traceback (gh #41)
        _fail(f"can't create from template {template!r}: {exc}")
        sys.exit(2)
    _echo(doc["id"])


@main.command("import")
@click.argument("file", type=click.Path(path_type=Path))
@click.option("--title", help="Document title (default: the file's title, else its name).")
@click.option("--template", default="blank",
              help="Template whose look to use (theme, columns, cover); its placeholder text is not added.")
@click.option("--theme", help="Theme name, overriding the template's.")
@click.option("--split", type=click.Choice(["paragraph", "section"]), default="paragraph",
              help="One text block per paragraph (default), or per section between headings.")
@click.option("--data-dir", type=click.Path(path_type=Path))
@click.option("--json", "as_json", is_flag=True, help="Machine-readable result: id, title, blocks, images, notes.")
def import_cmd(file, title, template, theme, split, data_dir, as_json) -> None:
    """Create a document from a Markdown (.md) or Word (.docx) file.

    Headings, paragraphs, lists, tables, quotes, code, images and footnotes become blocks,
    exactly as the editor's Import does. Images a Markdown file refers to are read from
    its own folder; remote images stay links and nothing is fetched. Prints the new
    document id; anything that needs a look is listed on stderr.
    """
    from . import importers, themes
    from . import templates as tpl
    from .config import codraft_toml_table
    from .server import house_defaults
    from .store import Invalid, Store

    try:
        size = file.stat().st_size
        if not file.is_file():
            raise OSError("it is not a file")
        if size > importers.MAX_IMPORT_BYTES:  # before reading it into memory
            raise Invalid(f"the file is too large to import ({importers.MAX_IMPORT_BYTES // (1024 * 1024)} MB max)")
        data = file.read_bytes()
    except OSError as exc:
        _fail(f"can't read {file}: {exc.strerror or exc}")
        sys.exit(2)
    except Invalid as exc:
        _fail(f"can't import {file.name}: {exc}")
        sys.exit(2)
    cfg = _cfg(data_dir=data_dir)
    table = codraft_toml_table()
    themes.configure(table.get("themes") if isinstance(table.get("themes"), dict) else None,
                     table.get("allowed_themes"), cfg.default_theme)
    tpl.configure(cfg.templates_dir)
    store = Store(Path(cfg.data_dir) / "codraft.db")
    try:
        doc, imp = importers.import_document(
            store, cfg, house_defaults(), file.name, data, title=title, template=template, theme=theme,
            split=split, resolve=importers.folder_resolver(file.parent))
    except Invalid as exc:  # a one-line reason, not a traceback
        _fail(f"can't import {file.name}: {exc}")
        sys.exit(2)
    if as_json:
        _echo(json.dumps({"id": doc["id"], "title": doc["title"], **imp.summary()}, indent=2))
        return
    for note in imp.notes:
        _echo(f"[note] {note}", file=sys.stderr)
    _echo(doc["id"])


# What ends a directory path on this OS: "/" everywhere, "\\" on Windows too.
_SEPARATORS = tuple(c for c in (os.sep, os.altsep) if c)

# Every format GET /api/docs/{id}/export serves (the README's CLI list).
EXPORT_FORMATS = ["pdf", "docx", "pptx", "png", "jpg", "html", "gif", "mp4"]


@main.command()
@click.argument("doc_ids", nargs=-1, required=True, metavar="DOC_ID...")
@click.option("-f", "--format", "fmts", type=click.Choice(EXPORT_FORMATS), multiple=True,
              help="Output format (default pdf). Repeat for several: -f pdf -f png.")
@click.option("-o", "--output", type=click.Path(),
              help="Output file, or a directory (one that exists, or a path ending in /) to write "
                   "<title>.<ext> into. Always a directory when exporting several documents or formats.")
@click.option("--data-dir", type=click.Path(path_type=Path),
              help="Render this data directory in-process; no server needed.")
@click.option("--standalone", is_flag=True,
              help="Render in-process from the configured data directory, even if a server is running.")
@click.option("--url", default=None, help="Export through the running server at this URL.")
@click.option("-p", "--port", type=int, help="Export through the running server on this port.")
@click.option("--strict", is_flag=True,
              help="Fail (exit 1, nothing written) when a block is cut off in the export.")
@click.option("--json", "as_json", is_flag=True,
              help="Print one JSON object per export (file, bytes, cut_off) instead of the status lines.")
@click.option("--since", "since", metavar="CHECKPOINT", default=None,
              help="Word only: a redline of what changed since this checkpoint (its name or id), "
                   "as tracked changes.")
@click.option("--pending", is_flag=True,
              help="Word only: the pending suggestions as tracked changes.")
def export(doc_ids, fmts, output, data_dir, standalone, url, port, strict, as_json, since, pending) -> None:
    """Export documents: PDF, DOCX, PPTX, PNG, JPG, HTML, GIF or MP4.

    With --port or --url it exports through that running server. With --data-dir or
    --standalone it needs no server: it starts the app in-process on a private loopback
    port, renders through the same print route and shuts down. With neither, it uses the
    server on the configured port if one is running and renders in-process if not.

    Several documents and formats share one browser:

        langstage-codraft export DOC1 DOC2 -f pdf -f png -o out/ --data-dir .codraft

    A block whose content is taller than the fixed height it was given is cut off in the
    export. That gets a [warn] line naming the block; --strict makes it an error.

    A Word export can be a redline for a reviewer who works in Word, with the changes as
    tracked changes they can accept or reject:

        langstage-codraft export DOC_ID -f docx --since "Sent to legal" -o redline.docx
        langstage-codraft export DOC_ID -f docx --pending -o suggestions.docx
    """
    import httpx

    from .render import auth_headers
    from .standalone import (
        NoData,
        Standalone,
        _detail,
        cut_off_of,
        export_filename,
        export_params,
        output_path,
        redline_kw,
    )

    def _fail(msg: str) -> None:  # with --json, stdout carries only the JSON lines
        _echo(f"[fail] {msg}", **({"file": sys.stderr} if as_json else {}))

    fmts = list(dict.fromkeys(fmts)) or ["pdf"]
    if since is not None and pending:
        raise click.UsageError("--since and --pending make two different redlines; pass one")
    if (since is not None or pending) and fmts != ["docx"]:
        raise click.UsageError("--since and --pending make a Word redline: use -f docx (alone)")
    live = url is not None or port is not None
    if live and (data_dir is not None or standalone):
        raise click.UsageError("--data-dir / --standalone render in-process; --port / --url export through a "
                               "running server. Pass one or the other.")
    jobs = [(d, f) for d in dict.fromkeys(doc_ids) for f in fmts]
    many = len(jobs) > 1
    # -o names a directory when it is one, or ends in a separator (`-o out/`, `-o .`); pathlib
    # drops the trailing slash, so look at the raw text (gh #70).
    into_dir = many or (output is not None and (output.endswith(_SEPARATORS) or Path(output).is_dir()))
    output = Path(output) if output is not None else None
    if into_dir and output is not None and output.is_file():
        raise click.UsageError(f"-o {output} is a file; with several documents or formats it must be a directory"
                               if many else f"-o names a directory, but {output} is a file")

    cfg = _cfg(port=port, data_dir=data_dir)
    base = url or f"http://{cfg.host}:{cfg.port}"
    in_process = data_dir is not None or standalone
    if not live and not in_process:
        # No flag says which: a server on the configured port if there is one, else in-process.
        try:
            httpx.get(f"{base}/api/health", headers=auth_headers(cfg), timeout=2)
        except httpx.HTTPError:
            in_process = True
            if not as_json:
                _echo(f"No server at {base}; rendering in-process from {Path(cfg.data_dir).resolve()}")

    sa = None
    if in_process:
        sa = Standalone(cfg=cfg)
        try:
            sa.start()
        except NoData as exc:
            _fail(f"{exc}; pass --data-dir, or --port / --url to export through a running server")
            sys.exit(1)
        except Exception as exc:  # noqa: BLE001
            _fail(f"could not start the in-process renderer: {type(exc).__name__}: {exc}")
            sys.exit(1)

    def fetch(doc_id: str, fmt: str):
        if sa is not None:
            return sa.get(doc_id, fmt, **({"strict": True} if strict else {}), **redline_kw(since, pending))
        # The configured password / proxy secret, as the server checks them on loopback too (gh #2).
        return httpx.get(f"{base}/api/docs/{doc_id}/export",
                         params=export_params(fmt, strict=strict, since=since, pending=pending),
                         headers=auth_headers(cfg), timeout=180)

    def report(doc_id: str, fmt: str, **fields) -> None:
        if as_json:
            _echo(json.dumps({"doc_id": doc_id, "format": fmt, **fields}))

    failed = 0
    written: set[Path] = set()
    try:
        if into_dir and output is not None:
            output.mkdir(parents=True, exist_ok=True)
        for doc_id, fmt in jobs:
            try:
                r = fetch(doc_id, fmt)
            except httpx.HTTPError as exc:
                if sa is not None:
                    _fail(f"{doc_id} ({fmt}): the in-process renderer did not answer ({type(exc).__name__})")
                    failed += 1
                    continue
                _fail(f"no Codraft server at {base} ({type(exc).__name__}); start one with "
                      "`langstage-codraft run`, pass --port / --url, or render without a server: --data-dir DIR")
                sys.exit(1)
            if r.status_code == 409 and strict:
                cut = cut_off_of(r)
                _fail(f"{doc_id} ({fmt}): not written (--strict): {_detail(r)[:600]}")
                report(doc_id, fmt, ok=False, file=None, cut_off=cut, error="cut_off")
                failed += 1
                continue
            if r.status_code != 200:
                report(doc_id, fmt, ok=False, file=None, cut_off=[], error=f"{r.status_code}: {_detail(r)[:300]}")
                if sa is not None and r.status_code == 404 and _is_missing_document(r, doc_id):
                    _fail(f"{doc_id}: not found in {Path(cfg.data_dir).resolve()} (see `langstage-codraft list`)")
                elif sa is not None and r.status_code == 404:
                    # Another 404, such as an unknown --since checkpoint: say what's
                    # missing, not that the document is (gh #68).
                    _fail(f"{doc_id}: {_detail(r)[:300]}")
                elif many or sa is not None:
                    _fail(f"{doc_id} ({fmt}): {r.status_code}: {_detail(r)[:300]}")
                else:
                    _fail(f"{r.status_code}: {r.text[:300]}")
                failed += 1
                continue
            name = export_filename(r, doc_id, fmt)
            if into_dir:
                out = (output or Path(".")) / name
                if out in written:  # two documents with the same title
                    out = out.with_name(f"{doc_id}-{name}")
            else:
                out = output_path(r, output or Path(name))  # multi-page images / HTML come zipped
            written.add(out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(r.content)
            cut = cut_off_of(r)
            report(doc_id, fmt, ok=True, file=str(out), bytes=len(r.content), cut_off=cut)
            if as_json:
                continue
            _ok(f"wrote {out} ({len(r.content)} bytes)")
            if cut:
                _warn(f"{doc_id}: {len(cut)} block{'s are' if len(cut) != 1 else ' is'} cut off in {out.name}, so "
                      "part of the content does not print: "
                      + ", ".join(f"{c['block_id']} (page {c['page']})" for c in cut)
                      + ". Give the block more height (or auto height), "
                      + ("shrink or remove a reserved area (Design), " if r.headers.get("X-Codraft-Reserved-Area")
                         else "")
                      + "or shorten it (one on auto height that is still cut off is taller than a page: "
                      + "split it into several blocks); --strict makes this an error.")
    finally:
        if sa is not None:
            sa.close()
    if failed:
        sys.exit(1)


@main.command()
@click.option("--data-dir", type=click.Path(path_type=Path))
@click.option("-p", "--port", type=int, help="Port of a running Codraft server (for view_pages).")
def mcp(data_dir, port) -> None:
    """Serve Codraft documents over MCP on stdio (for Claude Code, Cursor, Claude Desktop...).

    Works on the same data directory as `run`, with or without a server running. For
    view_pages it uses the server on the configured port if one is up; otherwise it
    starts an in-process renderer the first time the tool is called.
    """
    from . import templates as tpl
    from . import themes
    from .config import codraft_toml_table
    from .mcp_server import build_mcp_server
    from .render import Renderer, auth_headers, set_renderer, set_renderer_factory
    from .store import Store, set_store

    cfg = _cfg(data_dir=data_dir, port=port)
    set_store(Store(Path(cfg.data_dir) / "codraft.db"))
    table = codraft_toml_table()
    themes.configure(table.get("themes") if isinstance(table.get("themes"), dict) else None,
                     table.get("allowed_themes"), cfg.default_theme)
    tpl.configure(cfg.templates_dir)
    host = "127.0.0.1" if cfg.host in ("localhost", "0.0.0.0", "::") else cfg.host
    try:
        import httpx

        httpx.get(f"http://{host}:{cfg.port}/api/health", timeout=1)
        set_renderer(Renderer(f"http://{host}:{cfg.port}", Path(cfg.data_dir) / "renders",
                              headers=auth_headers(cfg)))
    except Exception:  # noqa: BLE001 - no server: view_pages renders in-process on first use (gh #44)
        from .standalone import lazy_renderer

        set_renderer_factory(lazy_renderer(cfg))
    from .server import house_defaults
    from .standalone import close_lazy_renderer

    server = build_mcp_server(cfg, house_defaults())
    restore = _close_on_signal(close_lazy_renderer)
    try:
        server.run("stdio")
    finally:
        # However the server stopped (the client closed stdin, an error), stop the
        # in-process renderer now, while the interpreter can still do it cleanly. Left to
        # atexit, its shutdown printed a traceback on every exit (gh #63).
        close_lazy_renderer()
        restore()


def _close_on_signal(cleanup):
    """On SIGTERM or Ctrl+C, run ``cleanup`` and then let the signal end the process the
    way it would have without a handler. Returns a function that puts the previous
    handlers back; does nothing where handlers can't be set (not the main thread).

    The signal is not turned into an exception for ``finally`` to see: the stdio server
    reads stdin with a blocking read in a thread, which nothing can interrupt, so unwinding
    through its event loop waits for the client to close stdin. A client that sends
    SIGTERM has stopped waiting for that.
    """
    import os
    import signal

    previous: dict = {}

    def on_signal(signum, _frame):
        for s in previous:  # a second signal while cleaning up ends the process at once
            signal.signal(s, signal.SIG_DFL)
        cleanup()
        os.kill(os.getpid(), signum)
        os._exit(128 + signum)  # only where the signal above isn't delivered before kill() returns

    def restore() -> None:
        for s, handler in previous.items():
            try:
                signal.signal(s, handler)
            except (ValueError, OSError, TypeError):
                pass
        previous.clear()

    try:
        for s in (signal.SIGTERM, signal.SIGINT):
            previous[s] = signal.signal(s, on_signal)
    except (ValueError, OSError):
        restore()
    return restore


@main.command("install-browser")
def install_browser_cmd() -> None:
    """Download Chromium for export and the agent's view_pages tool."""
    from .render import install_browser

    code = install_browser()
    if code == 0:
        _ok("Chromium installed: export and view_pages are ready")
    else:
        _fail("Chromium install failed; see the output above")
    sys.exit(code)


if __name__ == "__main__":  # pragma: no cover
    main()
