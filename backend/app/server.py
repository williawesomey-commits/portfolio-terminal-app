"""The web server: the screens and the numbers, for this Mac only.

Run `python -m app.server` to start it, and press Control-C to stop it.
"""

import argparse
import json
import logging
import math
import signal
import socket
import sqlite3
import sys
import threading
import time
import traceback
from collections.abc import Callable, Collection, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import FrameType

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.candles import (
    MOST_BYTES,
    Moves,
    Pages,
    answer,
    for_reader,
    is_chart,
    is_page,
    read_watching,
)
from app.live import WAITING, AccountReader, Hub
from app.markets.plan import Chart, Watching
from app.markets.reader import MarketReader, Markets
from app.markets.yield_keeper import YieldKeeper
from app.record import RecordKeeper
from app.snapshot import paused
from app.store import Store

# By name, because it is called __main__ when it is the program.
log = logging.getLogger("app.server")

HOST, PORT = "127.0.0.1", 8620
SCREENS = Path(__file__).parents[2] / "frontend" / "dist"
OWN_HOSTS = frozenset({"127.0.0.1", "localhost"})
# The last one is the screens while they are being worked on.
OWN_PAGES = frozenset({"http://127.0.0.1:8620", "http://localhost:8620", "http://127.0.0.1:5173"})

# On every answer: no copy is kept, and no other site's page can use it.
PRIVATE = {
    "Cache-Control": "no-store",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}

LET_GO = 5  # seconds for all the threads to end, as TWS can keep one of them waiting


def _later(seconds: float, act: Callable[[], None]) -> None:
    timer = threading.Timer(seconds, act)
    timer.daemon = True  # or the server would wait for it to stop
    timer.start()


def make_app(
    hub: Hub,
    screens: Path | None,
    markets: Markets | None = None,
    watch: Callable[[Watching], None] = lambda watching: None,
    now: Callable[[], float] = time.monotonic,
    after: Callable[[float, Callable[[], None]], None] = _later,
) -> FastAPI:
    """`screens` is the folder they are built in, or None when they aren't. `watch` is told what
    the open pages show, as `markets` is to have it."""
    # Its own pages about itself load code from another site, so they are left out.
    app = FastAPI(openapi_url=None)
    app.add_middleware(OwnPagesOnly)
    pages = Pages(now, lambda shown: markets and watch(for_reader(shown, markets)), after)

    @app.get("/api/snapshot")
    def snapshot() -> Response:
        _, latest = hub.latest()
        if latest is None:
            return Response(_json(_why(hub)), 503, media_type="application/json")
        if problem := hub.problem():
            latest = paused(latest, problem)
        return Response(_json(latest), media_type="application/json")

    @app.get("/api/stream")
    def stream(request: Request) -> Response:
        page = request.query_params.get("page")
        # 200 even without a snapshot: a browser never tries again after anything else.
        stream = events(hub, markets=markets, charts=pages.charts)
        return _PageStream(stream, pages, page if page and is_page(page) else None)

    if markets is not None:
        _add_candles(app, markets, pages)
    if screens is not None:
        app.mount("/", StaticFiles(directory=screens, html=True))
    else:

        @app.get("/")
        def not_built() -> Response:
            return PlainTextResponse(
                "The screens aren't built yet. Run npm run build in the frontend folder, "
                "then start the server again.",
                404,
            )

    return app


class _PageStream(StreamingResponse):
    """Says when it begins and when it has ended, however that comes about."""

    def __init__(self, text: Iterator[str], pages: Pages, page: str | None) -> None:
        super().__init__(text, media_type="text/event-stream")
        self._pages, self._page = pages, page

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._page is None:
            return await super().__call__(scope, receive, send)
        self._pages.open(self._page)
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._pages.close(self._page)


def _add_candles(app: FastAPI, markets: Markets, pages: Pages) -> None:
    """Both read what is asked by hand, as FastAPI's own refusal would repeat it."""

    @app.get("/api/bars")
    def bars(request: Request) -> Response:
        symbol, frame = (request.query_params.get(name) for name in ("symbol", "frame"))
        if not is_chart(symbol, frame):
            return PlainTextResponse("That isn't a ticker and a candle size.", 400)
        return Response(_json(answer(markets, symbol, frame)), media_type="application/json")

    @app.put("/api/watching")
    async def watching(request: Request) -> Response:
        body = b""
        async for part in request.stream():
            body += part
            if len(body) > MOST_BYTES:
                break
        said = read_watching(body) if len(body) <= MOST_BYTES else None
        if said is None:
            return PlainTextResponse("That isn't a list of tickers.", 400)
        pages.show(*said)
        return Response(status_code=204)


def events(
    hub: Hub,
    beat: float = 10,
    markets: Markets | None = None,
    charts: Callable[[], Collection[Chart]] = frozenset,
    look: float = 1,
) -> Iterator[str]:
    """The stream's text, one event at a time, until the hub is closed.

    "here" comes when there is no new snapshot, and says what is wrong as long as there is none, or
    that the reader has stopped. "bars" comes when any of `charts` has moved, which is looked at
    every `look` seconds.
    """
    sent: dict | None = None
    moves = Moves(markets, charts) if markets else None
    number, latest = hub.latest()
    while not hub.is_closed():
        is_new = latest is not None and latest is not sent
        if is_new:
            sent = latest
            yield _event("snapshot", latest)
        # Even with a new one, for a page opened after the reader has stopped.
        if not is_new or hub.problem():
            yield _event("here", _why(hub) if latest is None else {"problem": hub.problem()})

        seen, until = number, time.monotonic() + beat
        while number == seen and not hub.is_closed() and (left := until - time.monotonic()) > 0:
            number, latest = hub.wait(seen, min(left, look) if moves else left)
            for body in moves.new() if moves else ():
                yield _event("bars", body)


def _why(hub: Hub) -> dict:
    return {"problem": hub.problem() or WAITING}


def _event(name: str, body: dict) -> str:
    return f"event: {name}\ndata: {_json(body)}\n\n"


def _json(body: object) -> str:
    """On one line, as an event needs."""
    return json.dumps(_finite(body), allow_nan=False, separators=(",", ":"))


def _finite(x: object) -> object:
    """The same with None for any figure that is no number, which JSON doesn't have."""
    match x:
        case float():
            return x if math.isfinite(x) else None
        case dict():
            return {key: _finite(value) for key, value in x.items()}
        case list() | tuple():
            return [_finite(value) for value in x]
    return x


class OwnPagesOnly:
    """Refuses what another site's page asks for, on every path, and lets no browser keep a copy.

    An error is logged by its type and place alone, because its text can hold account data.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self._app(scope, receive, send)
        has_started = False

        async def send_uncached(message: Message) -> None:
            nonlocal has_started
            if message["type"] == "http.response.start":
                has_started = True
                MutableHeaders(scope=message).update(PRIVATE)
            await send(message)

        refusal = PlainTextResponse("Only this app's own pages can ask.", 403)
        answer = self._app if _is_own(Headers(scope=scope)) else refusal
        try:
            await answer(scope, receive, send_uncached)
        except Exception as error:
            place = traceback.extract_tb(error.__traceback__)[-1]
            log.error("%s at %s:%s", type(error).__name__, place.filename, place.lineno)
            if not has_started:
                sorry = PlainTextResponse("Something went wrong in the app.", 500)
                await sorry(scope, receive, send_uncached)


def _is_own(headers: Headers) -> bool:
    """A page that points its own name at this Mac still sends that name as the Host, and another
    site's fetch sends its Origin. A plain GET from another site, such as an <img>, sends none, as
    our own page does. It gets its answer, and PRIVATE has the browser keep it from that page."""
    hosts = [host.lower().partition(":")[0] for host in headers.getlist("host")]
    return (
        len(hosts) == 1
        and hosts[0] in OWN_HOSTS
        and all(origin in OWN_PAGES for origin in headers.getlist("origin"))
    )


class Server(uvicorn.Server):
    """Ends the open pages' streams as soon as it is told to stop, so that none holds it up."""

    def __init__(self, config: uvicorn.Config, hub: Hub) -> None:
        super().__init__(config)
        self._hub = hub

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        # Its own way would raise the signal again at the end, and skip letting go of TWS.
        self.force_exit = self.should_exit and sig == signal.SIGINT  # a second time
        self.should_exit = True
        self._hub.close()


def take_port() -> socket.socket:
    taken = socket.socket()
    try:
        taken.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # or it waits after a stop
        taken.bind((HOST, PORT))
        taken.listen()
    except OSError:
        taken.close()
        raise
    return taken


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.server", description="Show your account in the browser."
    )
    parser.add_argument(
        "--paused", action="store_true", help="say how much of the market's hours it was paused"
    )
    if parser.parse_args(argv).paused:
        return _say_paused()
    try:
        taken = take_port()
    except OSError:
        return _fail(f"Port {PORT} is taken, so the app is most likely already running.")
    with taken:
        store = _open_store()
        if store is None:
            return 1
        log_only_our_own()
        try:
            _serve(taken, store)
        except KeyboardInterrupt:  # before the server listens for it, or while the threads end
            pass
    return 0


def _serve(taken: socket.socket, store: Store) -> None:
    hub = Hub()
    markets = Markets()
    prices = MarketReader(markets, store)
    threads = [
        AccountReader(hub, store, markets=markets),
        prices,
        YieldKeeper(markets, store),
        RecordKeeper(store),
    ]
    screens = SCREENS if (SCREENS / "index.html").is_file() else None
    config = uvicorn.Config(
        make_app(hub, screens, markets, prices.watch),
        access_log=False,
        log_config=None,
        lifespan="off",
        ws="none",
        server_header=False,
        timeout_graceful_shutdown=2,
    )
    running = Server(config, hub)
    with _its_terminal_can_close(running):
        try:
            for thread in threads:
                thread.start()
            print(f"Open http://{HOST}:{PORT}. Press Control-C here to stop.", flush=True)
            running.run(sockets=[taken])
        finally:
            hub.close()
            for thread in threads:
                thread.stop()
            until = time.monotonic() + LET_GO
            for thread in threads:
                if thread.is_alive():
                    thread.join(max(0, until - time.monotonic()))
            store.close()


@contextmanager
def _its_terminal_can_close(running: Server) -> Iterator[None]:
    """Closing its window stops the app as Control-C does. The shell and the system can each say
    so, so this lasts until everything is let go. Under nohup the app stays, as it was asked to."""
    before = signal.getsignal(signal.SIGHUP)
    if before != signal.SIG_IGN:
        signal.signal(signal.SIGHUP, running.handle_exit)
    try:
        yield
    finally:
        signal.signal(signal.SIGHUP, before)


def log_only_our_own() -> None:
    """Every library is silent, because its text can hold an account number."""
    shown = logging.StreamHandler()
    shown.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M"))
    logging.getLogger("app").addHandler(shown)
    logging.getLogger().addHandler(logging.NullHandler())


def _open_store() -> Store | None:
    try:
        return Store()
    except (OSError, sqlite3.Error) as error:
        _fail(f"The app can't open its data file ({type(error).__name__}).")
        return None


def _say_paused() -> int:
    store = _open_store()
    if store is None:
        return 1
    try:
        since = store.counted_since()
        share = store.paused_share(since) if since else None
    finally:
        store.close()
    if share is None:
        print("No market hours have been counted yet")
    else:
        print(f"Paused {share:.0%} of market hours since {since:%B} {since.day}")
    return 0


def _fail(why: str) -> int:
    print(why, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
