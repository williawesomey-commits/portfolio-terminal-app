"""The web server. Nothing here opens TWS, the Keychain, the app's own port or its data file."""

import http.client
import json
import logging
import os
import signal
import socket
import sqlite3
import threading
import time
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
import uvicorn
from fastapi.testclient import TestClient

import invented
from app import server
from app.broker.ibkr import Bar, KnownContract
from app.candles import PAGE_IS_GONE, Pages
from app.live import STUCK, STUCK_AFTER, WAITING, Hub
from app.markets.plan import Watching, shares_held
from app.markets.shared import Markets
from app.server import events, main, make_app
from app.store import Store

SNAPSHOT = {"clock": "2:05 pm", "account": {"value": 20_827, "day": None}, "name": "é\nTwo"}
EVIL = "https://evil.example"


@pytest.fixture
def hub():
    return Hub()


@pytest.fixture
def screens(tmp_path):
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<p>The screens</p>")
    (folder / "assets" / "app.js").write_text("draw()")
    return folder


def browser(app):
    return TestClient(app, base_url="http://127.0.0.1:8620")


def read(event):
    """One event's name and what it carries."""
    name, data, *rest = event.split("\n")
    assert rest == ["", ""]  # one line of data, then the blank one that ends an event
    return name.removeprefix("event: "), json.loads(data.removeprefix("data: "))


# the snapshot


def test_before_the_first_snapshot_it_says_why(hub):
    page = browser(make_app(hub, None))
    answer = page.get("/api/snapshot")
    assert (answer.status_code, answer.json()) == (503, {"problem": WAITING})
    hub.say("TWS is closed.")
    answer = page.get("/api/snapshot")
    assert (answer.status_code, answer.json()) == (503, {"problem": "TWS is closed."})


def test_the_snapshot_is_what_the_hub_has(hub):
    hub.put(SNAPSHOT)
    answer = browser(make_app(hub, None)).get("/api/snapshot")
    assert (answer.status_code, answer.json()) == (200, SNAPSHOT)
    assert answer.headers["content-type"] == "application/json"


def test_a_figure_that_is_no_number_is_missing(hub):
    hub.put({"value": float("nan"), "list": [{"day": float("inf")}, (1.5, float("-inf"))]})
    text = browser(make_app(hub, None)).get("/api/snapshot").text
    assert json.loads(text) == {"value": None, "list": [{"day": None}, [1.5, None]]}
    assert read(next(events(hub)))[1] == json.loads(text)
    assert "NaN" not in text and "Infinity" not in text


# the stream


def test_the_stream_gives_the_snapshot_then_here_then_a_change(hub):
    hub.put(SNAPSHOT)
    stream = events(hub, beat=0.01)
    assert read(next(stream)) == ("snapshot", SNAPSHOT)
    assert read(next(stream)) == ("here", {"problem": None})
    assert read(next(stream)) == ("here", {"problem": None})
    hub.put(SNAPSHOT | {"clock": "2:06 pm, paused"} | {"name": "changed"})
    name, body = read(next(stream))
    assert (name, body["clock"]) == ("snapshot", "2:06 pm, paused")


def test_the_stream_says_what_is_wrong_until_there_is_a_snapshot(hub):
    stream = events(hub, beat=60)
    assert read(next(stream)) == ("here", {"problem": WAITING})
    hub.say("TWS is closed.")
    assert read(next(stream)) == ("here", {"problem": "TWS is closed."})
    hub.say(None)
    assert read(next(stream)) == ("here", {"problem": WAITING})
    hub.put(SNAPSHOT)
    assert read(next(stream)) == ("snapshot", SNAPSHOT)


def test_the_stream_says_when_the_reader_has_stopped_and_when_it_goes_on():
    seconds = [0.0]
    hub = Hub(lambda: seconds[0])
    hub.turn()
    hub.put(SNAPSHOT)
    stream = events(hub, beat=0.01)
    assert read(next(stream)) == ("snapshot", SNAPSHOT)
    assert read(next(stream)) == ("here", {"problem": None})
    seconds[0] = STUCK_AFTER
    assert read(next(stream)) == ("here", {"problem": STUCK})

    # A page opened now hears it at once, and never takes the numbers for live ones.
    late = events(hub, beat=60)
    assert [read(next(late)) for _ in range(2)] == [
        ("snapshot", SNAPSHOT),
        ("here", {"problem": STUCK}),
    ]
    page = browser(make_app(hub, None))
    answer = page.get("/api/snapshot").json()
    assert (answer["link"], answer["problem"]) == ("paused", STUCK)
    assert answer["clock"] == "2:05 pm, paused"

    threading.Timer(0.02, hub.turn).start()
    assert read(next(late)) == ("here", {"problem": None})
    assert page.get("/api/snapshot").json() == SNAPSHOT


def test_a_change_is_sent_at_once(hub):
    hub.put(SNAPSHOT)
    stream = events(hub, beat=60)
    next(stream)
    threading.Timer(0.02, hub.put, [{"clock": "2:06 pm", "value": 1}]).start()
    assert read(next(stream))[1]["clock"] == "2:06 pm"


def test_the_stream_ends_when_the_hub_closes(hub):
    hub.put(SNAPSHOT)
    stream = events(hub, beat=60)
    next(stream)
    threading.Timer(0.02, hub.close).start()
    assert list(stream) == []
    assert list(events(hub)) == []


# the candles

NOW = datetime(2026, 12, 28, 15, tzinfo=UTC)
NINE_THIRTY = 1_798_468_200  # that day, in New York


def candle(number, close, open=None):
    return Bar(NINE_THIRTY + number * 300, open, close, close, close, 10.0)


@pytest.fixture
def markets():
    return Markets(lambda: NOW)


def watching_page(hub, markets, seconds=None):
    """A page, and everything the reader was told to follow."""
    told = []
    clock = (lambda: seconds[0]) if seconds else time.monotonic
    app = make_app(hub, None, markets, told.append, clock)
    return browser(app), told, app


def test_the_candles_there_are_come_at_once(hub, markets):
    markets.keep("AMD", "5m", [candle(0, 100.5, 100), candle(1, 101)])
    page, _, _ = watching_page(hub, markets)
    answer = page.get("/api/bars?symbol=AMD&frame=5m")
    assert (answer.status_code, answer.json()) == (
        200,
        {
            "symbol": "AMD",
            "frame": "5m",
            "bars": [
                [NINE_THIRTY, 100, 100.5, 100.5, 100.5, 10],
                [NINE_THIRTY + 300, None, 101, 101, 101, 10],
            ],
            "dividends": {"steps": [], "sure": False},
            "problem": None,
            "coming": False,
            "whole": True,
        },
    )


def test_candles_that_are_not_there_yet_are_said_to_come(hub, markets):
    page, _, _ = watching_page(hub, markets)
    answer = page.get("/api/bars?symbol=AMD&frame=Week").json()
    assert (answer["bars"], answer["problem"], answer["coming"]) == ([], None, True)


def test_a_ticker_ibkr_does_not_know_is_not_coming(hub, markets):
    markets.know({}, {"ZZZ": "IBKR has no such symbol. U1234567"})
    page, _, _ = watching_page(hub, markets)
    answer = page.get("/api/bars?symbol=ZZZ&frame=Day").json()
    assert (answer["bars"], answer["problem"], answer["coming"]) == ([], "IBKR has no ZZZ", False)


def test_what_is_wrong_with_a_chart_comes_with_it_and_without_an_account_number(hub, markets):
    markets.say("AMD", "5m", "Too many requests for U1234567.")
    page, _, _ = watching_page(hub, markets)
    answer = page.get("/api/bars?symbol=AMD&frame=5m").json()
    assert (answer["problem"], answer["coming"]) == ("Too many requests for U***4567.", True)


def test_a_yield_has_no_candles_inside_a_day(hub, markets):
    page, _, _ = watching_page(hub, markets)
    answer = page.get("/api/bars?symbol=US10Y&frame=5m").json()
    assert (answer["problem"], answer["coming"]) == ("Yields come once a day", False)


BAD_SYMBOLS = ["", "amd", "AMD ", "AMD\n", "1AMD", "AMD/SMH", "A.", ".TO", "A..B", "É", "A" * 21]


@pytest.mark.parametrize("symbol", BAD_SYMBOLS)
def test_what_is_no_ticker_is_refused_and_not_repeated(hub, markets, symbol):
    page, told, _ = watching_page(hub, markets)
    answer = page.get("/api/bars", params={"symbol": symbol, "frame": "Day"})
    assert (answer.status_code, answer.text) == (400, "That isn't a ticker and a candle size.")
    for body in ({"symbols": [symbol], "bars": []}, {"symbols": [], "bars": [[symbol, "Day"]]}):
        answer = page.put("/api/watching", json=body)
        assert (answer.status_code, answer.text) == (400, "That isn't a list of tickers.")
    assert told == []


@pytest.mark.parametrize("query", ["", "symbol=AMD", "frame=5m", "symbol=AMD&frame=15m"])
def test_a_candle_size_the_app_does_not_keep_is_refused(hub, markets, query):
    page, _, _ = watching_page(hub, markets)
    assert page.get(f"/api/bars?{query}").status_code == 400


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"{",
        b"\xff",
        b"[]",
        b"null",
        b"{}",
        b'{"symbols": "AMD", "bars": []}',
        b'{"symbols": [1], "bars": []}',
        b'{"symbols": [], "bars": ["AMD"]}',
        b'{"symbols": [], "bars": [["AMD"]]}',
        b'{"symbols": [], "bars": [["AMD", "5m", 1]]}',
        b'{"symbols": [], "bars": [["AMD", "15m"]]}',
        b'{"symbols": [], "bars": [["AMD", ["5m"]]]}',
        b'{"symbols": [], "bars": [], "page": 5}',
        json.dumps({"symbols": [f"A{k}" for k in range(201)], "bars": []}).encode(),
        json.dumps({"symbols": [], "bars": [[f"A{k}", "Day"] for k in range(201)]}).encode(),
        b"[" * 100_000,
        b" " * 100_000,
    ],
)
def test_anything_else_to_watch_is_refused(hub, markets, body):
    page, told, _ = watching_page(hub, markets)
    assert page.put("/api/watching", content=body).status_code == 400
    assert told == []


def test_the_reader_follows_what_the_page_shows(hub, markets):
    page, told, _ = watching_page(hub, markets)
    body = {"symbols": ["AMD", "NVDL"], "bars": [["AMD", "5m"], ["AMD", "Day"], ["NVDL", "Week"]]}
    answer = page.put("/api/watching", json=body)
    assert (answer.status_code, answer.content) == (204, b"")
    # AMD is in the lists and followed, so its days come anyway. As a chart they would be asked for every minute.
    assert told == [Watching(("NVDL",), (("AMD", "5m"), ("NVDL", "Week")))]


def test_a_holding_on_a_board_is_not_told_as_the_us_share(hub, markets):
    """Or one held in pounds would lose its price while Portfolio is open."""
    markets.hold([replace(invented.MARGIN.holdings[0], symbol="VOD", currency="GBP")])
    page, told, _ = watching_page(hub, markets)
    page.put("/api/watching", json={"symbols": ["VOD"], "bars": [["VOD", "Day"], ["VOD", "5m"]]})
    assert told == [Watching((), ())]
    assert shares_held(told[0], markets.holdings()) == {"VOD": markets.holdings()[0].con_id}
    answer = page.get("/api/bars?symbol=VOD&frame=5m").json()
    assert (answer["problem"], answer["coming"]) == ("VOD is held in GBP, so only days", False)
    assert page.get("/api/bars?symbol=VOD&frame=Day").json()["coming"] is True


def test_a_foreign_share_with_the_name_of_a_listed_one_is_not_coming(hub, markets):
    markets.hold([replace(invented.MARGIN.holdings[0], symbol="GLD", currency="GBP")])
    page, _, _ = watching_page(hub, markets)
    answer = page.get("/api/bars?symbol=GLD&frame=Day").json()
    assert (answer["problem"], answer["coming"]) == ("GLD is two different shares here", False)


def test_a_name_held_as_two_shares_is_not_said_to_be_coming(hub, markets):
    share = replace(invented.MARGIN.holdings[0], symbol="VOD", con_id=1)
    markets.hold([share, replace(share, con_id=2, currency="GBP")])
    page, _, _ = watching_page(hub, markets)
    answer = page.get("/api/bars?symbol=VOD&frame=Day").json()
    assert (answer["problem"], answer["coming"]) == ("VOD is two different shares here", False)


def test_two_pages_are_both_followed_until_one_is_gone(hub, markets):
    seconds = [0.0]
    page, told, _ = watching_page(hub, markets, seconds)
    page.put("/api/watching", json={"symbols": [], "bars": [["AMD", "5m"]], "page": "a"})
    page.put("/api/watching", json={"symbols": [], "bars": [["SPY", "1h"]], "page": "b"})
    assert told[-1].bars == (("AMD", "5m"), ("SPY", "1h"))
    page.put("/api/watching", json={"symbols": [], "bars": [["QQQ", "1h"]], "page": "b"})
    assert told[-1].bars == (("AMD", "5m"), ("QQQ", "1h"))
    seconds[0] = PAGE_IS_GONE
    page.put("/api/watching", json={"symbols": [], "bars": [["QQQ", "1h"]], "page": "b"})
    assert told[-1].bars == (("QQQ", "1h"),)


@pytest.mark.parametrize(
    "headers", [{"host": "evil.example"}, {"origin": EVIL}, {"origin": "null"}], ids=str
)
def test_no_other_site_can_say_what_is_watched(hub, markets, headers):
    page, told, _ = watching_page(hub, markets)
    body = {"symbols": ["AMD"], "bars": []}
    assert page.put("/api/watching", json=body, headers=headers).status_code == 403
    assert page.get("/api/bars?symbol=AMD&frame=Day", headers=headers).status_code == 403
    assert told == []


def test_the_apps_own_page_may_say_it(hub, markets):
    page, told, _ = watching_page(hub, markets)
    body = {"symbols": ["AMD"], "bars": [["AMD", "5m"]]}
    # A browser names the page's own address with every PUT.
    headers = {"origin": "http://127.0.0.1:8620", "sec-fetch-site": "same-origin"}
    assert page.put("/api/watching", json=body, headers=headers).status_code == 204
    assert told[-1].bars == (("AMD", "5m"),)


def test_a_candle_that_moves_is_sent_to_whoever_watches_it(hub, markets):
    markets.keep("AMD", "5m", [candle(0, 100), candle(1, 101)])
    markets.keep("SPY", "5m", [candle(0, 500)])
    hub.put(SNAPSHOT)
    stream = events(hub, 60, markets, lambda: {("AMD", "5m")}, look=0.01)
    assert read(next(stream))[0] == "snapshot"

    def move():
        markets.keep("SPY", "5m", [candle(0, 501)])
        markets.keep("AMD", "5m", [candle(0, 100), candle(1, 102), candle(2, 103)])

    threading.Timer(0.03, move).start()
    assert read(next(stream)) == (
        "bars",
        {
            "symbol": "AMD",
            "frame": "5m",
            "bars": [
                [NINE_THIRTY + 300, None, 102, 102, 102, 10],
                [NINE_THIRTY + 600, None, 103, 103, 103, 10],
            ],
            "dividends": {"steps": [], "sure": False},
            "problem": None,
            "coming": False,
            "whole": False,
        },
    )


def test_a_list_that_is_cleared_and_comes_again_is_sent_whole(hub, markets):
    """As after a split. A page left open would keep the old closes before the new ones."""
    markets.keep("AMD", "Day", [candle(k, 200) for k in range(5)])
    hub.put(SNAPSHOT)
    stream = events(hub, 2, markets, lambda: {("AMD", "Day")}, look=0.01)
    next(stream)

    def said(*bars):
        threading.Timer(0.03, markets.keep, ["AMD", "Day", bars]).start()
        body = read(next(stream))[1]
        return [b[4] for b in body["bars"]], body["whole"], body["coming"]

    assert said() == ([], True, True)
    assert said(candle(3, 100), candle(4, 100)) == ([100, 100], True, False)
    assert said(candle(3, 100), candle(4, 101)) == ([101], False, False)
    assert said(candle(3, 100)) == ([100], True, False)  # the last one is gone


def test_a_symbol_that_means_another_share_now_lets_go_of_its_candles(hub, markets):
    markets.keep("AMD", "5m", [candle(0, 200)])
    hub.put(SNAPSHOT)
    stream = events(hub, 2, markets, lambda: {("AMD", "5m")}, look=0.01)
    next(stream)
    threading.Timer(0.03, markets.forget, ["AMD"]).start()
    body = read(next(stream))[1]
    assert (body["bars"], body["whole"], body["coming"]) == ([], True, True)


def test_what_a_dividend_took_off_comes_with_the_candles_and_when_it_is_found(hub, markets):
    share = KnownContract(1, "STK", "AMD", "USD")
    markets.know({"AMD": share}, {})
    markets.keep("AMD", "Day", [candle(0, 200)])
    hub.put(SNAPSHOT)
    stream = events(hub, 60, markets, lambda: {("AMD", "Day"), ("AMD", "Week")}, look=0.01)
    next(stream)
    asked = datetime.now(UTC)
    threading.Timer(0.03, markets.step_down, ["AMD", [(NINE_THIRTY, 0.98)], asked]).start()
    found = [read(next(stream))[1] for _ in range(2)]
    assert {body["frame"] for body in found} == {"Day", "Week"}
    for body in found:
        assert body["dividends"] == {"steps": [[NINE_THIRTY, 0.98]], "sure": True}
        assert (body["bars"], body["whole"]) == ([], False)  # none of them moved
    page, _, _ = watching_page(hub, markets)
    assert page.get("/api/bars?symbol=AMD&frame=5m").json()["dividends"] == found[0]["dividends"]


def test_a_list_that_only_lets_go_of_its_oldest_sends_its_end(hub, markets):
    """As a 5m chart does every day. All of it each minute would be a lot to send."""
    markets.keep("AMD", "5m", [candle(k, 200) for k in range(5)])
    hub.put(SNAPSHOT)
    stream = events(hub, 2, markets, lambda: {("AMD", "5m")}, look=0.01)
    next(stream)
    now = [candle(k, 200) for k in range(2, 5)] + [candle(5, 201)]
    threading.Timer(0.03, markets.keep, ["AMD", "5m", now]).start()
    body = read(next(stream))[1]
    assert ([b[4] for b in body["bars"]], body["whole"]) == ([201], False)


def test_a_page_whose_stream_ended_is_dropped_a_minute_later(hub, markets):
    told, later = [], []
    app = make_app(hub, None, markets, told.append, after=lambda s, do: later.append((s, do)))
    page = browser(app)
    page.put("/api/watching", json={"symbols": [], "bars": [["AMD", "5m"]], "page": "a"})
    threading.Timer(0.05, hub.close).start()
    page.get("/api/stream?page=a")
    assert told[-1].bars == (("AMD", "5m"),)
    [(seconds, drop)] = later
    assert seconds == 60
    drop()
    assert told[-1] == Watching()


def test_a_page_that_is_back_within_the_minute_stays(markets):
    told, later = [], []
    pages = Pages(time.monotonic, told.append, lambda _, do: later.append(do))
    chart = Watching((), (("AMD", "5m"),))
    pages.show("a", chart)
    pages.open("a")
    pages.close("a")
    pages.open("a")
    later[0]()
    assert told == [chart]
    pages.close("a")
    later[0]()  # not a minute since the second one ended
    assert told == [chart]
    later[1]()
    assert told == [chart, Watching()]


def test_a_closed_window_ends_its_stream_on_a_real_connection(hub, markets):
    """Nobody tells the server but the connection itself."""
    later = threading.Event()
    app = make_app(hub, None, markets, after=lambda s, do: later.set())
    hub.put(SNAPSHOT)
    running = uvicorn.Server(uvicorn.Config(app, "127.0.0.1", 0, log_level="error"))
    thread = threading.Thread(target=running.run)
    thread.start()
    try:
        while not running.started:
            time.sleep(0.01)
        port = running.servers[0].sockets[0].getsockname()[1]
        window = http.client.HTTPConnection("127.0.0.1", port)
        window.request("GET", "/api/stream?page=a")
        window.getresponse().read(20)
        assert not later.is_set()
        window.sock.shutdown(socket.SHUT_RDWR)
        window.close()
        for number in range(200):  # each wakes the stream, which then finds nobody there
            hub.put(SNAPSHOT | {"clock": f"{number}", "today": number})
            if later.wait(0.02):
                break
        assert later.is_set()
    finally:
        hub.close()
        running.should_exit = True
        thread.join(5)


def test_a_ticker_that_is_refused_later_is_said_on_the_stream(hub, markets):
    hub.put(SNAPSHOT)
    stream = events(hub, 60, markets, lambda: {("ZZZ", "Day"), ("AMD", "Day")}, look=0.01)
    next(stream)
    threading.Timer(0.03, markets.know, [{}, {"ZZZ": "IBKR has no such symbol."}]).start()
    name, body = read(next(stream))
    assert (name, body["symbol"], body["bars"]) == ("bars", "ZZZ", [])
    assert (body["problem"], body["coming"]) == ("IBKR has no ZZZ", False)
    threading.Timer(0.03, markets.know, [{}, {}]).start()  # the next day it is asked for again
    assert read(next(stream))[1]["coming"] is True


def test_looking_for_candles_brings_no_more_beats(hub, markets):
    hub.put(SNAPSHOT)
    stream = events(hub, 0.2, markets, lambda: set(), look=0.01)
    next(stream)
    start = time.monotonic()
    assert read(next(stream)) == ("here", {"problem": None})
    assert time.monotonic() - start > 0.15


def test_the_stream_with_candles_ends_when_the_hub_closes(hub, markets):
    hub.put(SNAPSHOT)
    stream = events(hub, 60, markets, lambda: set(), look=60)
    next(stream)
    threading.Timer(0.02, hub.close).start()
    assert list(stream) == []


# who may ask

PATHS = ["/", "/assets/app.js", "/api/snapshot", "/api/stream", "/nothing", "/docs"]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize(
    "headers",
    [
        {"host": "evil.example"},
        {"host": "evil.example:8620"},
        {"host": "127.0.0.1.evil.example"},
        {"host": "localhost.evil.example:8620"},
        {"host": "[::1]:8620"},
        {"host": ""},
        {"origin": EVIL},
        {"origin": "null"},
        {"origin": ""},
        {"origin": "http://127.0.0.1"},
        {"origin": "http://127.0.0.1:86200"},
        {"origin": "https://127.0.0.1:8620"},
        {"origin": "http://localhost:5173"},
    ],
    ids=str,
)
def test_no_other_site_gets_anything(hub, screens, path, headers):
    hub.put(SNAPSHOT)
    answer = browser(make_app(hub, screens)).get(path, headers=headers)
    assert answer.status_code == 403
    assert "20827" not in answer.text and "screens" not in answer.text
    assert "access-control-allow-origin" not in answer.headers


@pytest.mark.parametrize("twice", ["host", "origin"])
def test_a_second_host_or_origin_does_not_slip_past(hub, twice):
    good = {"host": "127.0.0.1:8620", "origin": "http://127.0.0.1:8620"}[twice]
    page = browser(make_app(hub, None))
    answer = page.get("/api/snapshot", headers=[(twice, good), (twice, EVIL)])
    assert answer.status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"host": "127.0.0.1"},
        {"host": "localhost:8620"},
        {"host": "LocalHost:8620"},
        {"host": "127.0.0.1:5173", "origin": "http://127.0.0.1:5173"},
        {"origin": "http://127.0.0.1:8620"},
        {"origin": "http://localhost:8620"},
    ],
    ids=str,
)
def test_its_own_pages_get_it(hub, headers):
    hub.put(SNAPSHOT)
    answer = browser(make_app(hub, None)).get("/api/snapshot", headers=headers)
    assert answer.status_code == 200
    assert not [name for name in answer.headers if name.startswith("access-control")]


def test_asking_ahead_as_another_site_gets_no_leave(hub):
    ask = {"origin": "http://127.0.0.1:5173", "access-control-request-method": "GET"}
    answer = browser(make_app(hub, None)).options("/api/snapshot", headers=ask)
    assert answer.status_code == 405
    assert not [name for name in answer.headers if name.startswith("access-control")]


# the screens


def test_it_gives_the_built_screens(hub, screens):
    page = browser(make_app(hub, screens))
    assert page.get("/").text == "<p>The screens</p>"
    assert page.get("/assets/app.js").text == "draw()"
    assert page.get("/nothing").status_code == 404
    assert page.get("/../t.sqlite").status_code == 404


def test_without_built_screens_it_says_how_to_build_them(hub):
    answer = browser(make_app(hub, None)).get("/")
    assert answer.status_code == 404
    assert "npm run build" in answer.text


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_librarys_own_pages_are_off(hub, path):
    """They load code from another site."""
    assert browser(make_app(hub, None)).get(path).status_code == 404


def test_nothing_is_kept_by_the_browser_or_given_to_another_site(hub, screens):
    page = browser(make_app(hub, screens))
    answers = [page.get(p) for p in ("/", "/assets/app.js", "/api/snapshot", "/nothing")]
    hub.put(SNAPSHOT)
    answers += [page.get("/api/snapshot"), page.get("/", headers={"host": "evil.example"})]
    assert [a.status_code for a in answers] == [200, 200, 503, 404, 200, 403]
    assert {a.headers["cache-control"] for a in answers} == {"no-store"}
    # Another site's <img> or <script> sends no Origin, so its browser has to refuse it.
    assert {a.headers["cross-origin-resource-policy"] for a in answers} == {"same-origin"}
    assert {a.headers["x-content-type-options"] for a in answers} == {"nosniff"}


def test_an_error_is_logged_without_its_text(hub, monkeypatch, caplog):
    def fail():
        raise ValueError("U1234567 holds 20827")

    monkeypatch.setattr(hub, "latest", fail)
    answer = browser(make_app(hub, None)).get("/api/snapshot")
    assert answer.status_code == 500
    assert answer.headers["cache-control"] == "no-store"
    assert "ValueError at" in caplog.text
    assert "1234567" not in caplog.text + answer.text
    assert "20827" not in caplog.text + answer.text


# the program


class Fake(threading.Thread):
    """Stands in for a reader. It writes down what happens to it."""

    def __init__(self, said, does=None, stuck=False):
        super().__init__(daemon=True)
        self.said, self.does, self.stuck = said, does, stuck
        self.ending = threading.Event()

    def run(self):
        self.said.append("started")
        if self.does:
            self.does()
        (threading.Event() if self.stuck else self.ending).wait()
        self.said.append("ended")

    def stop(self):
        self.said.append("told to stop")
        self.ending.set()

    def watch(self, watching):
        self.said.append(watching)


class NotedStore(Store):
    said: list

    def close(self):
        self.said.append("store closed")
        super().close()


@pytest.fixture
def said():
    return []


@pytest.fixture
def program(monkeypatch, tmp_path, said):
    """main() on a free port, with fake threads and a store of its own."""
    with socket.socket() as spare:
        spare.bind(("127.0.0.1", 0))
        port = spare.getsockname()[1]

    def store():
        made = NotedStore(tmp_path / "t.sqlite")
        made.said = said
        return made

    monkeypatch.setattr(server, "PORT", port)
    monkeypatch.setattr(server, "SCREENS", tmp_path)
    monkeypatch.setattr(server, "Store", store)
    monkeypatch.setattr(
        server, "AccountReader", lambda hub, store, markets: Fake(said, lambda: hub.put(SNAPSHOT))
    )
    # Without these two, a test would reach the real TWS and the internet.
    monkeypatch.setattr(server, "MarketReader", lambda markets, store: Fake(said))
    monkeypatch.setattr(server, "YieldKeeper", lambda markets, store: Fake(said))
    monkeypatch.setattr(server, "RecordKeeper", lambda store: Fake(said))
    loggers = [logging.getLogger(), logging.getLogger("app")]
    before = [(list(each.handlers), each.level) for each in loggers]
    yield port
    for each, (handlers, level) in zip(loggers, before, strict=True):
        each.handlers[:] = handlers
        each.setLevel(level)


def ask_then_end(port, how, got, returned):
    """What a page and then a hand on the keyboard do. A stream is left open."""
    page = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    until = time.monotonic() + 5
    try:
        # Before main() has the port, a signal would end the tests and not the program.
        while page.sock is None:
            try:
                page.connect()
            except ConnectionRefusedError:
                if time.monotonic() > until:
                    raise
                time.sleep(0.01)
        page.request("GET", "/api/stream")
        answer = page.getresponse()
        got["status"], got["event"] = answer.status, answer.readline()
    finally:
        got["at"] = time.monotonic()
        if not returned.is_set():
            os.kill(os.getpid(), how)
    # The page is still there, and reads on until the server lets go.
    got["rest"] = answer.read()


def run_and_end(port, how=signal.SIGINT):
    got, returned = {}, threading.Event()
    hand = threading.Thread(target=ask_then_end, args=(port, how, got, returned), daemon=True)
    hand.start()
    try:
        got["code"] = main([])
    finally:
        returned.set()
    got["took"] = time.monotonic() - got["at"]
    hand.join(5)
    return got


@pytest.mark.parametrize("how", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP])
def test_it_runs_until_control_c_and_lets_everything_go(program, said, capfd, how):
    got = run_and_end(program, how)
    assert (got["code"], got["status"], got["event"]) == (0, 200, b"event: snapshot\n")
    assert got["took"] < 1.5  # less than the two seconds an open page could cost
    assert said[:4] == ["started"] * 4
    assert said[4:8] == ["told to stop"] * 4  # all at once, before waiting for any
    assert sorted(said[8:]) == [*["ended"] * 4, "store closed"]
    assert said[-1] == "store closed"
    out, err = capfd.readouterr()
    assert f"http://127.0.0.1:{program}" in out
    assert err == ""


def test_a_thread_that_is_stuck_does_not_hold_it_up(program, said, monkeypatch):
    monkeypatch.setattr(server, "LET_GO", 0.1)
    monkeypatch.setattr(
        server,
        "AccountReader",
        lambda hub, store, markets: Fake(said, lambda: hub.put(SNAPSHOT), stuck=True),
    )
    got = run_and_end(program)
    assert (got["code"], got["took"] < 1.5) == (0, True)
    assert said[-1] == "store closed"


def test_a_closed_terminal_can_say_so_twice(program, said, monkeypatch):
    """The shell and the system each do, and the second comes while the threads are ending."""

    class Again(Fake):
        def stop(self):
            os.kill(os.getpid(), signal.SIGHUP)
            super().stop()

    monkeypatch.setattr(
        server, "AccountReader", lambda hub, store, markets: Again(said, lambda: hub.put(SNAPSHOT))
    )
    before = signal.getsignal(signal.SIGHUP)
    assert run_and_end(program, signal.SIGHUP)["code"] == 0
    assert said[-1] == "store closed"
    assert signal.getsignal(signal.SIGHUP) == before


def test_one_started_to_outlive_its_terminal_does(program, said, monkeypatch):
    """nohup starts it with the signal ignored."""
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    seen = []
    monkeypatch.setattr(
        server,
        "RecordKeeper",
        lambda store: Fake(said, lambda: seen.append(signal.getsignal(signal.SIGHUP))),
    )
    try:
        run_and_end(program)
        assert seen == [signal.SIG_IGN]
    finally:
        signal.signal(signal.SIGHUP, before)


def test_a_second_copy_ends_before_it_touches_anything(program, monkeypatch, capsys):
    def never(*_):
        raise AssertionError("a second copy has started something")

    for name in ("Store", "AccountReader", "MarketReader", "YieldKeeper", "RecordKeeper"):
        monkeypatch.setattr(server, name, never)
    with socket.create_server(("127.0.0.1", program)):
        assert main([]) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.count("\n") == 1 and "already running" in err


def test_it_listens_on_this_mac_only(program):
    with server.take_port() as taken:
        assert taken.getsockname() == ("127.0.0.1", program)


def test_a_data_file_that_cannot_be_opened_is_one_sentence(program, said, monkeypatch, capsys):
    def broken():
        raise sqlite3.OperationalError("unable to open /Users/someone/U1234567")

    monkeypatch.setattr(server, "Store", broken)
    for arguments in ([], ["--paused"]):
        assert main(arguments) == 1
        out, err = capsys.readouterr()
        assert (out, err) == ("", "The app can't open its data file (OperationalError).\n")
    assert said == []


def test_what_is_logged_is_the_apps_own(program, capfd):
    server.log_only_our_own()
    logging.getLogger("app.live").error("Said by the app.")
    logging.getLogger("uvicorn.error").error("U1234567")
    logging.getLogger("some.library").error("U1234567")
    _, err = capfd.readouterr()
    assert "Said by the app." in err
    assert "1234567" not in err


# the hours


def test_the_share_paused(program, tmp_path, said, capsys):
    before = Store(tmp_path / "t.sqlite")
    before.add_hours(date(2026, 12, 29), 880, 100)
    before.add_hours(date(2026, 12, 30), 0, 20)
    before.close()
    # A copy that is running holds the port, and doesn't matter.
    with socket.create_server(("127.0.0.1", program)):
        assert main(["--paused"]) == 0
    assert capsys.readouterr().out == "Paused 12% of market hours since December 29\n"
    assert said == ["store closed"]


def test_no_hours_yet(program, capsys):
    assert main(["--paused"]) == 0
    assert capsys.readouterr().out == "No market hours have been counted yet\n"
