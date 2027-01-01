"""The broker on a real ib_async IB, with only the socket replaced.

The other tests fake IB itself, so they can't notice if ib_async behaves differently.
"""

import asyncio
from contextlib import suppress
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from ib_async import IB, BarData, Contract, ContractDetails, Execution
from ib_async._pb.ConfigResponse_pb2 import ConfigResponse
from ib_async.util import getLoop

from app import probe
from app.broker.ibkr import (
    DROPPED,
    OTHER_LOGIN,
    Broker,
    BrokerRefused,
    BrokerUnavailable,
    KnownContract,
    ModelGreeks,
    QuoteValues,
    TwsSettings,
    contract_for,
    from_known,
    held_share,
    known_option,
)
from app.markets.quotes import mark_of
from invented import option

ACCOUNT = "U1234567"


class Wire:
    """Stands in for ib_async's client: sends nothing, and replies as TWS would."""

    def __init__(self, ib):
        self.ib, self.sent, self.replies, self._next = ib, [], {}, 100
        self.connected = True

    def isConnected(self):
        return self.connected

    isReady = isConnected

    def getReqId(self):
        self._next += 1
        return self._next

    def disconnect(self):
        pass

    def startupError(self, *_):
        pass

    def drop(self):
        """What ib_async does when TWS closes the connection."""
        self.connected = False
        self.ib.wrapper.connectionClosed()

    def __getattr__(self, name):
        def send(*args):
            if not self.connected:
                raise ConnectionError("Not connected")
            self.sent.append((name, *args))
            reply = self.replies.get(name)
            if reply:
                def deliver():
                    self.ib.wrapper.tcpDataArrived()
                    reply(self.ib.wrapper, *args)
                    self.ib.wrapper.tcpDataProcessed()

                getLoop().call_later(0.001, deliver)

        return send


@pytest.fixture
def wire():
    asyncio.set_event_loop(asyncio.new_event_loop())
    ib = IB()
    ib.client = Wire(ib)
    ib.wrapper.managedAccounts(ACCOUNT)  # TWS sends this before a connection counts as made
    ib.client.replies["reqContractDetails"] = _found
    ib.client.broker = broker = Broker(ib)
    broker.request_timeout = broker.history_timeout = broker.data_timeout = 0.2
    broker.pnl_settle_time = 0.05
    broker.notice_time = 0.05
    yield ib.client
    asyncio.get_event_loop().close()
    asyncio.set_event_loop(None)


def _found(w, req_id, contract, *_):
    details = Contract.create(
        secType=contract.secType, symbol=contract.symbol, currency=contract.currency,
        exchange="SMART", primaryExchange="ARCA", conId=55,
    )
    w.contractDetails(req_id, ContractDetails(contract=details))
    w.contractDetailsEnd(req_id)


def names(wire):
    return [name for name, *_ in wire.sent]


def account_window(w, _subscribe, account):
    w.updateAccountValue("NetLiquidation", "10.5", "CAD", account)
    w.updatePortfolio(Contract(conId=1, symbol="XIC"), Decimal(2), Decimal(41), Decimal(82),
                      Decimal(40), Decimal(2), Decimal(0), account)
    w.accountDownloadEnd(account)


def test_account_window(wire):
    wire.replies["reqAccountUpdates"] = account_window
    assert wire.broker.account_values(ACCOUNT) == {("NetLiquidation", "CAD"): "10.5"}
    assert wire.broker.portfolio(ACCOUNT)[0].marketPrice == 41
    assert names(wire) == ["reqAccountUpdates"]


def test_an_account_that_never_answers(wire):
    with pytest.raises(BrokerRefused, match="in time"):
        wire.broker.account_values(ACCOUNT)


def test_silence_after_losing_ibkr_blames_the_lost_link(wire):
    wire.ib.wrapper.error(-1, 1100, "Connectivity between IB and the TWS has been lost.", "")
    with pytest.raises(BrokerUnavailable, match="IBKR Desktop"):
        wire.broker.account_values(ACCOUNT)


def test_a_dropped_connection_is_never_an_empty_answer(wire):
    """ib_async forgets everything when the connection drops, and would hand back empty lists."""
    wire.replies["reqAccountUpdates"] = account_window
    assert wire.broker.accounts() == [ACCOUNT]
    assert wire.broker.portfolio(ACCOUNT)
    wire.drop()
    for ask in (
        wire.broker.accounts,
        lambda: wire.broker.portfolio(ACCOUNT),
        lambda: wire.broker.account_values(ACCOUNT),
    ):
        with pytest.raises(BrokerUnavailable, match="connection to TWS was lost"):
            ask()


def test_the_probe_blames_a_dropped_connection_and_nothing_else(wire):
    """Before, it said XIC wasn't held and that a TWS setting was wrong."""
    wire.replies["reqAccountUpdates"] = account_window

    def drop_at_the_first_contract_lookup(*_):
        wire.drop()

    wire.replies["reqContractDetails"] = drop_at_the_first_contract_lookup
    checks = {c.key: c for c in probe.run(wire.broker, None, ["SPY"])}
    assert checks["accounts"].status == "INFO"  # still connected at this point
    for key in ("quotes", "history:SPY", "dividends", "toronto"):
        assert (checks[key].status, checks[key].detail) == ("FAIL", DROPPED), key


def test_a_drop_before_profit_and_margin_does_not_blame_a_setting(wire):
    wire.drop()
    checks = {c.key: c for c in probe.run(wire.broker, None, ["SPY"])}
    assert {checks[k].detail for k in ("accounts", "pnl", "margin", "toronto")} == {DROPPED}


def holding_windows(wire, held):
    """TWS answers with these holdings, as contract ids by account, each time it is asked."""

    def send_window(w, _subscribe, account):
        for tag, currency in (
            ("NetLiquidation", "CAD"), ("CashBalance", "BASE"), ("FuturesPNL", "BASE"),
            ("AccruedCash", "BASE"), ("AccruedDividend", "CAD"),
        ):  # fmt: skip
            w.updateAccountValue(tag, "10", currency, account)
        for con_id in held[account]:
            contract = Contract(conId=con_id, symbol="QLD", secType="STK", currency="USD")
            w.updatePortfolio(contract, *(Decimal(n) for n in (5, 2, 10, 1, 5, 0)), account)
        w.accountDownloadEnd(account)

    wire.replies["reqAccountUpdates"] = send_window
    wire.replies["reqExecutions"] = lambda w, req_id, *_: w.execDetailsEnd(req_id)


def test_a_holding_sold_while_tws_was_on_the_other_account_is_gone(wire):
    """ib_async keeps an account's old rows until TWS says they are zero, which it may never do."""
    held = {ACCOUNT: [1, 2], "U7654321": [3]}
    holding_windows(wire, held)
    broker = wire.broker
    broker.window_age = -1  # every look moves TWS, unless it is on that account already
    assert [h.con_id for h in broker.facts(ACCOUNT).holdings] == [1, 2]
    broker.facts("U7654321")
    held[ACCOUNT] = [2]
    assert [h.con_id for h in broker.facts(ACCOUNT).holdings] == [2]
    assert [h.con_id for h in broker.facts(ACCOUNT).holdings] == [2]


def test_running_profit_and_its_end(wire):
    held = {ACCOUNT: [1, 2]}
    holding_windows(wire, held)
    wire.replies["reqPnL"] = lambda w, req_id, *_: w.pnl(req_id, 7.0, 0.0, 0.0)
    wire.replies["reqPnLSingle"] = lambda w, req_id, _account, _model, con_id: w.pnlSingle(
        req_id, Decimal(5), float(con_id), 0.0, 0.0, 10.0
    )
    broker = wire.broker
    broker.follow_profit(ACCOUNT)
    broker.listen(0.1)
    facts = broker.facts(ACCOUNT)
    assert (facts.day, [(h.day, h.live_value) for h in facts.holdings]) == (7, [(1, 10), (2, 10)])
    # IBKR's own way to say that a holding is gone, while TWS is on its account.
    contract = Contract(conId=2, symbol="QLD", secType="STK", currency="USD")
    wire.ib.wrapper.updatePortfolio(contract, *[Decimal(0)] * 6, ACCOUNT)
    broker.window_age = -1
    broker.follow_profit(ACCOUNT)
    assert names(wire).count("cancelPnLSingle") == 1
    assert names(wire).count("reqPnLSingle") == 2
    getLoop().call_later(0.02, wire.drop)
    with pytest.raises(BrokerUnavailable) as caught:
        broker.listen(1)
    assert str(caught.value) == DROPPED
    with pytest.raises(BrokerUnavailable):
        broker.facts(ACCOUNT)


def test_positions(wire):
    def reply(w):
        w.position(ACCOUNT, Contract(conId=1), Decimal(3), Decimal(9))
        w.position(ACCOUNT, Contract(conId=2), Decimal(0), Decimal(0))
        w.positionEnd()

    wire.replies["reqPositions"] = reply
    assert [p.position for p in wire.broker.positions()] == [3]


def test_pnl(wire):
    wire.replies["reqPnL"] = lambda w, req_id, *_: w.pnl(req_id, 5.0, -1.0, None)
    got = wire.broker.pnl(ACCOUNT)
    assert (got.daily, got.unrealized, got.realized) == (5.0, -1.0, None)
    assert names(wire) == ["reqPnL", "cancelPnL"]


def test_the_first_pnl_answer_is_not_trusted(wire):
    """TWS can send a gain first, then the real loss a second later."""

    def reply(w, req_id, *_):
        w.pnl(req_id, 5.0, 40.0, 0.0)
        getLoop().call_later(0.01, send, w, req_id, 6.0, 35.0)
        getLoop().call_later(0.03, send, w, req_id, 7.0, -30.0)

    def send(w, req_id, daily, unrealised):
        w.tcpDataArrived()
        w.pnl(req_id, daily, unrealised, 0.0)
        w.tcpDataProcessed()

    wire.replies["reqPnL"] = reply
    got = wire.broker.pnl(ACCOUNT)
    assert (got.daily, got.unrealized) == (7.0, -30.0)


@pytest.mark.parametrize("answers_first", [True, False])
def test_losing_ibkr_while_waiting_for_pnl_is_named(wire, answers_first):
    def reply(w, req_id, *_):
        if answers_first:
            w.pnl(req_id, 5.0, 40.0, 0.0)
        w.error(-1, 1100, "Connectivity between IB and the TWS has been lost.", "")

    wire.replies["reqPnL"] = reply
    with pytest.raises(BrokerUnavailable, match="lost its connection to IBKR"):
        wire.broker.pnl(ACCOUNT)
    assert names(wire)[-1] == "cancelPnL"


def test_pnl_that_never_answers_is_missing(wire):
    assert wire.broker.pnl(ACCOUNT).daily is None
    assert names(wire) == ["reqPnL", "cancelPnL"]


def test_fills_and_their_refusal(wire):
    def reply(w, req_id, _filter):
        w.execDetails(req_id, Contract(conId=1), Execution(execId="1", acctNumber=ACCOUNT))
        w.execDetailsEnd(req_id)

    wire.replies["reqExecutions"] = reply
    assert len(wire.broker.fills()) == 1

    wire.replies["reqExecutions"] = lambda w, req_id, _: w.error(
        req_id, 321, "Error validating request: The API interface is currently in Read-Only mode.", ""
    )
    with pytest.raises(BrokerRefused, match="Read-Only") as caught:
        wire.broker.fills()
    assert caught.value.code == 321


def test_fills_ask_for_the_whole_week(wire):
    """Without this TWS sends only today's trades, whatever its own trade list shows."""
    asked = []

    def reply(w, req_id, wanted):
        asked.append(wanted.lastNDays)
        w.execDetailsEnd(req_id)

    wire.replies["reqExecutions"] = reply
    assert wire.broker.fills() == []
    assert asked == [7]


def test_a_live_quote(wire):
    def reply(w, req_id, *_):
        w.marketDataType(req_id, 1)
        w.priceSizeTick(req_id, 1, 9.5, 100)
        w.priceSizeTick(req_id, 2, 9.75, 100)
        w.tickString(req_id, 59, "1.0,1.2,20270319,0.3")

    wire.replies["reqMktData"] = reply
    q = wire.broker.quote(contract_for("SPY"), "456")
    assert (q.bid, q.ask, q.last, q.kind) == (9.5, 9.75, None, "Live")
    assert (q.next_dividend_date, q.next_dividend) == (date(2027, 3, 19), 0.3)
    assert names(wire)[-3:] == ["reqMarketDataType", "reqMktData", "cancelMktData"]


def test_a_quote_waits_to_hear_whether_it_is_live(wire):
    def price_first(w, req_id, *_):
        w.priceSizeTick(req_id, 4, 9.5, 100)
        getLoop().call_later(0.02, late, w, req_id)

    def late(w, req_id):
        w.marketDataType(req_id, 1)
        w.tcpDataProcessed()

    wire.replies["reqMktData"] = price_first
    assert wire.broker.quote(contract_for("SPY")).kind == "Live"


def test_a_delayed_quote_says_why(wire):
    def reply(w, req_id, *_):
        w.error(req_id, 10167, "Requested market data is not subscribed. Displaying delayed.", "")
        w.marketDataType(req_id, 3)
        w.priceSizeTick(req_id, 68, 9.5, 100)

    wire.replies["reqMktData"] = reply
    q = wire.broker.quote(contract_for("SPY"))
    assert (q.last, q.kind) == (9.5, "Delayed") and "delayed" in q.note


def test_an_unsubscribed_quote(wire):
    wire.replies["reqMktData"] = lambda w, req_id, *_: w.error(req_id, 354, "Not subscribed.", "")
    with pytest.raises(BrokerRefused, match="subscription"):
        wire.broker.quote(contract_for("SPY"))


def test_history(wire):
    def reply(w, req_id, *_):
        w.historicalData(req_id, BarData(date="20261223", close=Decimal(5)))
        w.historicalDataEnd(req_id, "", "")

    wire.replies["reqHistoricalData"] = reply
    (bar,) = wire.broker.bars(contract_for("SPY"), "1 D", "1 day")
    assert (bar.time, bar.close, bar.open) == (1797984000, 5.0, None)


def test_history_refused_and_history_unanswered(wire):
    with pytest.raises(BrokerRefused, match="in time"):
        wire.broker.bars(contract_for("SPY"), "1 D", "1 day")
    assert "cancelHistoricalData" in names(wire)

    wire.replies["reqHistoricalData"] = lambda w, req_id, *_: w.error(
        req_id, 162, "Historical Market Data Service error message:No market data permissions", ""
    )
    with pytest.raises(BrokerRefused, match="subscription"):
        wire.broker.bars(contract_for("SPY"), "1 D", "1 day")


def test_earliest(wire):
    wire.replies["reqHeadTimeStamp"] = lambda w, req_id, *_: w.headTimestamp(req_id, "728317800")
    assert wire.broker.earliest(contract_for("SPY")) == date(1993, 1, 29)


def test_a_symbol_ibkr_does_not_know(wire):
    wire.replies["reqContractDetails"] = lambda w, req_id, *_: w.error(req_id, 200, "No security", "")
    with pytest.raises(BrokerRefused, match="does not recognise"):
        wire.broker.quote(contract_for("ZZZZ"))


def test_option_sample(wire):
    def details(w, req_id, contract, *_):
        if contract.secType != "OPT":
            return _found(w, req_id, contract)
        for i, strike in enumerate([contract.strike] if contract.strike else (8.0, 10.0, 12.0)):
            option = Contract.create(
                secType="OPT", symbol="SPY", currency="USD", exchange="SMART", right="C",
                lastTradeDateOrContractMonth=expiry, strike=strike, tradingClass="SPY",
                multiplier="100", conId=70 + i,
            )
            w.contractDetails(req_id, ContractDetails(contract=option))
        w.contractDetailsEnd(req_id)

    def chains(w, req_id, *_):
        w.securityDefinitionOptionParameter(req_id, "SMART", 55, "SPY", "100", [expiry], [8.0, 11.0])
        w.securityDefinitionOptionParameterEnd(req_id)

    def ticks(w, req_id, contract, *_):
        if contract.secType == "OPT":
            w.tickOptionComputation(req_id, 13, 0, 0.25, 0.5, 1.0, -1, -2, 0.1, -0.2, 9.9)
        else:
            w.priceSizeTick(req_id, 4, 9.9, 100)

    expiry = f"{date.today().year + 1}1217"
    wire.replies |= {"reqContractDetails": details, "reqSecDefOptParams": chains, "reqMktData": ticks}
    g = wire.broker.option_sample()
    assert (g.strike, g.delta, g.implied_vol, g.gamma) == (10.0, 0.5, 0.25, None)


def config(req_id, **settings):
    message = ConfigResponse(reqId=req_id)
    for name, value in settings.items():
        setattr(message.api.settings, name, value)
    message.lockAndExit.autoLogoffType = "logoff"
    message.lockAndExit.autoLogoffTime = "11:45"
    message.lockAndExit.autoLogoffPeriod = "PM"
    return message


@pytest.mark.parametrize("on", ["readOnlyApi", "prepareDailyPnL", "allowLocalhostOnly"])
def test_tws_settings_are_read_and_never_changed(wire, on):
    sent = dict.fromkeys(("readOnlyApi", "prepareDailyPnL", "allowLocalhostOnly"), False) | {on: True}
    wire.replies["reqConfig"] = lambda w, req_id: w.configResponseProtoBuf(
        config(req_id, masterClientId=1, **sent)
    )
    assert wire.broker.tws_settings() == TwsSettings(
        read_only=on == "readOnlyApi",
        master_client_id=1,
        daily_pnl=on == "prepareDailyPnL",
        localhost_only=on == "allowLocalhostOnly",
        end_of_day="logoff",
        end_of_day_time="11:45 PM",
    )
    assert names(wire) == ["reqConfig"]


def test_a_setting_tws_leaves_out_is_missing_not_off(wire):
    wire.replies["reqConfig"] = lambda w, req_id: w.configResponseProtoBuf(ConfigResponse(reqId=req_id))
    assert wire.broker.tws_settings() == TwsSettings(None, None, None, None, None, None)


def test_a_settings_request_that_never_answers(wire):
    with pytest.raises(BrokerRefused, match="in time"):
        wire.broker.tws_settings()


def test_a_refused_settings_request_is_explained(wire):
    wire.replies["reqConfig"] = lambda w, req_id: w.error(req_id, 321, "Error validating request", "")
    with pytest.raises(BrokerRefused, match="refused this"):
        wire.broker.tws_settings()


def test_history_without_a_subscription_is_marked_delayed(wire):
    def reply(delayed):
        def send(w, req_id, *_):
            if delayed:
                w.error(req_id, 2188, "Historical data is delayed by 900 seconds", "")
            bar = BarData(date="20261223", open=1, high=1, low=1, close=1, volume=1)
            w.historicalData(req_id, bar)
            w.historicalDataEnd(req_id, "", "")

        return send

    wire.replies["reqHistoricalData"] = reply(delayed=True)
    assert len(wire.broker.bars(contract_for("SPY"), "1 D", "1 day")) == 1
    assert wire.broker.history_is_delayed
    wire.replies["reqHistoricalData"] = reply(delayed=False)
    assert len(wire.broker.bars(contract_for("SPY"), "1 D", "1 day")) == 1
    assert not wire.broker.history_is_delayed


def one_bar(w, req_id, *_):
    w.historicalData(req_id, BarData(date="20261223", open=1, high=1, low=1, close=1, volume=1))
    w.historicalDataEnd(req_id, "", "")


def delayed_notice(wire, req_id, after):
    """TWS sends it after the bars, so ib_async has already forgotten which contract it was for."""
    w = wire.ib.wrapper
    getLoop().call_later(after, w.error, req_id, 2188, "Historical data is delayed by 900 seconds", "")


def test_the_delayed_notice_counts_when_it_comes_after_the_bars(wire):
    def reply(w, req_id, *_):
        one_bar(w, req_id)
        delayed_notice(wire, req_id, after=0.01)

    wire.replies["reqHistoricalData"] = reply
    wire.broker.bars(contract_for("SPY"), "1 D", "1 day")
    assert wire.broker.history_is_delayed


def test_a_delayed_notice_for_an_earlier_request_is_not_the_next_ones(wire):
    asked = []

    def never_answered_then_answered(w, req_id, *_):
        asked.append(req_id)
        if len(asked) == 2:
            delayed_notice(wire, asked[0], after=0)
            getLoop().call_later(0.01, one_bar, w, req_id)

    wire.replies["reqHistoricalData"] = never_answered_then_answered
    with pytest.raises(BrokerRefused, match="in time"):
        wire.broker.bars(contract_for("AAA"), "1 D", "1 day")
    assert len(wire.broker.bars(contract_for("BBB"), "1 D", "1 day")) == 1
    assert not wire.broker.history_is_delayed


def test_a_failed_lookup_does_not_keep_the_last_delayed_answer(wire):
    wire.broker.history_is_delayed = True
    wire.replies["reqContractDetails"] = lambda w, req_id, *_: w.error(req_id, 200, "No security", "")
    with pytest.raises(BrokerRefused):
        wire.broker.bars(contract_for("ZZZZ"), "1 D", "1 day")
    assert not wire.broker.history_is_delayed


@pytest.mark.parametrize("code", [2186, 10167])
def test_delayed_prices_that_were_promised_and_never_came(wire, code):
    def reply(w, req_id, *_):
        w.error(req_id, code, "Displaying delayed market data.", "")
        w.marketDataType(req_id, 3)

    wire.replies["reqMktData"] = reply
    got = wire.broker.quote(contract_for("SPY"))
    assert not got.has_price and got.kind == "Delayed"
    for status, detail in (probe._quotes(wire.broker, ["SPY"]), probe._dividends(wire.broker)):
        assert status == "FAIL" and "usual outside US market hours" in detail
        assert "is sending delayed" not in detail


@pytest.mark.parametrize("codes", [(2187, 10167), (10167, 2187)])
@pytest.mark.parametrize("priced", [True, False])
def test_dividends_refused_with_delayed_prices_say_so(wire, codes, priced):
    def reply(w, req_id, *_):
        for code in codes:
            w.error(req_id, code, "Generic tick data is not available", "")
        w.marketDataType(req_id, 3)
        if priced:
            w.priceSizeTick(req_id, 68, 9.5, 100)

    wire.replies["reqMktData"] = reply
    status, detail = probe._dividends(wire.broker)
    assert status == "FAIL"
    assert detail.count("IBKR won't send this with delayed prices") == 2  # SPY and KO


@pytest.mark.parametrize("code", [2186, 10167])
def test_both_delayed_price_messages_read_the_same(wire, code):
    def reply(w, req_id, *_):
        w.error(req_id, code, "Requested real-time market data requires additional subscription", "")
        w.marketDataType(req_id, 3)
        w.priceSizeTick(req_id, 68, 9.5, 100)

    wire.replies["reqMktData"] = reply
    got = wire.broker.quote(contract_for("SPY"))
    assert got.kind == "Delayed" and "no subscription for live ones" in got.note


# prices and candles that keep coming


def con_id(symbol):
    return int.from_bytes(symbol.encode())


def known(*unknown, silent=()):
    """TWS knows every symbol, by an id of its own, but for these."""

    def reply(w, req_id, contract, *_):
        if contract.symbol in unknown:
            w.error(req_id, 200, "No security definition has been found", "")
        elif contract.symbol not in silent:
            found = Contract.create(
                secType=contract.secType, symbol=contract.symbol, currency=contract.currency,
                exchange="SMART", primaryExchange="ARCA", conId=con_id(contract.symbol),
            )  # fmt: skip
            w.contractDetails(req_id, ContractDetails(contract=found))
            w.contractDetailsEnd(req_id)

    return reply


class Streams:
    """TWS streaming a delayed price for each symbol, with each request's number by symbol."""

    def __init__(self, wire):
        self.w, self.numbers = wire.ib.wrapper, {}
        wire.replies["reqContractDetails"] = known()
        wire.replies["reqMktData"] = self.start

    def start(self, w, req_id, contract, *_):
        self.numbers[contract.symbol] = req_id
        w.marketDataType(req_id, 3)
        w.priceSizeTick(req_id, 68, 9.5, 100)

    def send(self, symbol, last):
        self.w.priceSizeTick(self.numbers[symbol], 68, last, 100)


@pytest.fixture
def streams(wire):
    return Streams(wire)


def called(*symbols):
    return {s: contract_for(s) for s in symbols}


def asked(wire, name):
    """The symbols it was sent for, in order."""
    return [args[1].symbol for sent, *args in wire.sent if sent == name]


def lasts(broker):
    return {name: quote.last for name, quote in broker.watched().items()}


def test_many_prices_come_at_once(wire, streams):
    broker = wire.broker
    broker.watch(called("SPY", "XIU.TO"))
    assert broker.watched()["XIU.TO"] == QuoteValues()  # nothing has come yet
    broker.listen(0.02)
    streams.send("SPY", 9.75)
    assert lasts(broker) == {"SPY": 9.75, "XIU.TO": 9.5}
    assert {q.kind for q in broker.watched().values()} == {"Delayed"}
    assert [args for name, *args in wire.sent if name == "reqMarketDataType"] == [[3]]
    assert "cancelMktData" not in names(wire)


def test_another_set_leaves_alone_what_stays(wire, streams):
    broker = wire.broker
    broker.watch(called("SPY", "QQQ"))
    broker.listen(0.02)
    wire.sent.clear()
    broker.watch(called("QQQ", "IWM"))
    assert lasts(broker) == {"QQQ": 9.5, "IWM": None}
    assert asked(wire, "reqMktData") == ["IWM"]
    assert [args for name, *args in wire.sent if name == "cancelMktData"] == [
        [streams.numbers["SPY"]]
    ]
    wire.sent.clear()
    broker.watch(called("IWM", "QQQ"))
    assert wire.sent == []
    broker.watch({})
    assert names(wire) == ["cancelMktData"] * 2 and broker.watched() == {}


def test_more_than_60_prices_are_refused_before_anything_is_asked(wire, streams):
    broker = wire.broker
    broker.watch(called("SPY"))
    wire.sent.clear()
    with pytest.raises(BrokerRefused) as caught:
        broker.watch(called(*(f"A{n}" for n in range(61))))
    assert str(caught.value) == "The app follows 60 prices at once at most, and this asks for 61."
    assert wire.sent == [] and list(broker.watched()) == ["SPY"]


def test_there_are_never_more_than_60_even_while_the_set_changes(wire, streams):
    for letter in "AB":
        wire.broker.watch(called(*(f"{letter}{n}" for n in range(60))))
    held = most = 0
    for name in names(wire):
        held += (name == "reqMktData") - (name == "cancelMktData")
        most = max(most, held)
    assert (held, most) == (60, 60)


def test_a_symbol_ibkr_does_not_know_stops_no_other_price(wire, streams):
    wire.replies["reqContractDetails"] = known("ZZZZ")
    broker = wire.broker
    broker.watch(called("ZZZZ", "SPY"))
    broker.listen(0.02)
    assert lasts(broker) == {"ZZZZ": None, "SPY": 9.5}
    assert broker.watched()["ZZZZ"].note == "IBKR does not recognise this symbol."
    broker.watch(called("ZZZZ", "SPY"))
    assert asked(wire, "reqContractDetails") == ["ZZZZ", "SPY"]  # the answer would be the same


def test_a_symbol_that_was_not_answered_in_time_is_asked_for_again(wire, streams):
    wire.replies["reqContractDetails"] = known(silent=["SPY"])
    broker = wire.broker
    broker.watch(called("SPY", "QQQ"))
    assert "in time" in broker.watched()["SPY"].note
    wire.replies["reqContractDetails"] = known()
    broker.watch(called("SPY", "QQQ"))
    broker.listen(0.02)
    assert lasts(broker) == {"SPY": 9.5, "QQQ": 9.5}
    assert broker.watched()["SPY"].note is None


def test_a_price_ibkr_stopped_sending_is_missing_not_the_last_one(wire, streams):
    broker = wire.broker
    broker.watch(called("SPY", "QQQ"))
    broker.listen(0.02)
    streams.w.error(streams.numbers["SPY"], 354, "Requested market data is not subscribed.", "")
    got = broker.watched()
    assert not got["SPY"].has_price and "subscription" in got["SPY"].note
    assert got["QQQ"].last == 9.5


def test_prices_asked_for_with_other_figures_are_asked_for_again(wire, streams):
    broker = wire.broker
    broker.watch(called("SPY"))
    broker.watch(called("SPY", "QQQ"), {"SPY": "456"})
    ticks = [(args[1].symbol, args[2]) for name, *args in wire.sent if name == "reqMktData"]
    assert ticks == [("SPY", ""), ("SPY", "456"), ("QQQ", "")]
    assert names(wire).count("cancelMktData") == 1


def test_a_dividend_comes_with_a_watched_price_only_when_that_was_asked_for(wire, streams):
    """ib_async has one stream for a contract, and gives that back without asking TWS again."""
    broker, known = wire.broker, KnownContract(7, "STK", "SPY", "USD", primary="ARCA")
    broker.watch({"SPY": from_known(known)})
    assert not broker.quote(from_known(known), "456").has_dividends
    assert asked(wire, "reqMktData") == ["SPY"]
    broker.watch({"SPY": from_known(known)}, {"SPY": "456"})
    broker.listen(0.02)
    assert lasts(broker) == {"SPY": 9.5}
    streams.w.tickString(streams.numbers["SPY"], 59, "1.0,1.2,,")
    quote = broker.watched()["SPY"]
    assert quote.has_dividends and quote.next_dividend_date is None
    # The same id on its listing exchange is another question, though ib_async calls them equal.
    direct = from_known(replace(known, exchange="ARCA"))
    broker.watch({"SPY": direct}, {"SPY": "456"})
    exchanges = [args[1].exchange for name, *args in wire.sent if name == "reqMktData"]
    assert exchanges == ["SMART", "SMART", "ARCA"]
    broker.listen(0.02)
    streams.w.tickString(streams.numbers["SPY"], 59, "1.0,1.2,20270319,0.3")
    assert broker.watched()["SPY"].next_dividend_date == date(2027, 3, 19)


def test_one_contract_under_two_names_goes_on_until_both_are_gone(wire, streams):
    broker = wire.broker
    broker.watch({"one": contract_for("SPY"), "two": contract_for("SPY")})
    broker.watch({"two": contract_for("SPY")})
    broker.listen(0.02)
    assert lasts(broker) == {"two": 9.5} and "cancelMktData" not in names(wire)
    broker.watch({})
    assert names(wire).count("cancelMktData") == 1


def test_a_single_quote_does_not_end_a_watched_price(wire, streams):
    broker = wire.broker
    broker.watch(called("SPY"))
    assert broker.quote(contract_for("SPY")).last == 9.5
    streams.send("SPY", 9.75)
    assert lasts(broker) == {"SPY": 9.75} and "cancelMktData" not in names(wire)


def test_a_price_says_when_it_was_traded_and_when_it_was_last_heard_of(wire, streams):
    broker = wire.broker
    broker.watch(called("SPY"))
    broker.listen(0.02)
    quote = broker.watched()["SPY"]
    assert quote.traded_at is None and quote.heard_at is not None
    streams.w.tickString(streams.numbers["SPY"], 88, "1798470000")  # the delayed trade's
    traded = datetime.fromtimestamp(1_798_470_000, UTC)
    assert broker.watched()["SPY"].traded_at == traded


def test_a_market_data_farm_that_is_lost_and_comes_back(wire):
    def say(code, farm):
        wire.ib.wrapper.error(-1, code, f"Market data farm connection is so:{farm}", "")

    broker = wire.broker
    assert broker.farms_whole_since() == datetime.min.replace(tzinfo=UTC)
    assert broker.farms_lost_at() == ()
    start = datetime.now(UTC)
    say(2103, "usfarm")
    say(2103, "usfarm")  # still the same loss
    say(2103, "cashfarm")
    first, second = broker.farms_lost_at()
    assert start <= first <= second <= datetime.now(UTC)
    assert broker.farms_whole_since() is None
    say(2106, "ushmds")  # the one for history, which is another
    say(2104, "cashfarm")
    assert broker.farms_whole_since() is None
    before = datetime.now(UTC)
    say(2104, "usfarm")
    assert before <= broker.farms_whole_since() <= datetime.now(UTC)
    since = broker.farms_whole_since()
    say(2104, "usfarm")  # said again without having been lost
    assert broker.farms_whole_since() == since


@pytest.mark.parametrize("before_the_name", ["demand.", "demand:"])
def test_a_farm_that_sleeps_until_it_is_needed_is_not_lost(wire, before_the_name):
    say = wire.ib.wrapper.error
    say(-1, 2103, "Market data farm connection is broken:usfarm.nj", "")
    assert wire.broker.farms_whole_since() is None
    text = f"Market data farm connection is inactive but should be available upon {before_the_name}"
    say(-1, 2108, text + "cashfarm", "")
    assert wire.broker.farms_whole_since() is None
    say(-1, 2108, text + "usfarm.nj", "")
    assert wire.broker.farms_whole_since() is not None


def test_a_share_held_is_looked_up_by_its_id(wire, streams):
    def reply(w, req_id, contract, *_):
        found = Contract(conId=contract.conId, secType="STK", symbol="ZZZ", currency="EUR")
        w.contractDetails(req_id, ContractDetails(contract=found, longName="ZED SE"))
        w.contractDetailsEnd(req_id)

    wire.replies["reqContractDetails"] = reply
    known = wire.broker.look_up(held_share(9))
    [asked] = [args[1] for name, *args in wire.sent if name == "reqContractDetails"]
    assert (asked.conId, asked.symbol, asked.currency) == (9, "", "")
    assert (known.con_id, known.currency, known.exchange) == (9, "EUR", "SMART")


@pytest.mark.parametrize("sent", [0, -1])  # TWS has sent both for an empty side
def test_nobody_bidding_is_not_the_same_as_no_bid_yet(wire, streams, sent):
    broker, w = wire.broker, wire.ib.wrapper
    broker.watch({"777": from_known(known_option(777, "SPY", "OPT"))})
    broker.listen(0.02)
    [number] = streams.numbers.values()
    w.priceSizeTick(number, 67, 0.05, 10)
    w.priceSizeTick(number, 68, 5.0, 1)

    def mark():
        session = date(2026, 12, 28)
        traded = datetime(2026, 12, 28, 20, 45, tzinfo=UTC)
        evening = datetime(2026, 12, 28, 21, 20, tzinfo=UTC)
        quote = replace(broker.watched()["777"], traded_at=traded, heard_at=evening)
        return quote.no_bid, mark_of(option(777, "SPY", "C", 700, 1), quote, session).price

    assert mark() == (False, None)  # a trade far above what anyone asks now
    w.priceSizeTick(number, 66, sent, 0)
    assert mark() == (True, 0.025)
    w.priceSizeTick(number, 66, 0.03, 5)
    assert mark() == (False, 0.04)


def test_a_watched_option_has_its_greeks(wire, streams):
    broker = wire.broker
    held = known_option(777, "SPY", "OPT")
    broker.watch({"777": from_known(held)})
    assert "reqContractDetails" not in names(wire)  # its id is enough
    [sent] = [args[1] for name, *args in wire.sent if name == "reqMktData"]
    assert (sent.conId, sent.secType, sent.exchange) == (777, "OPT", "SMART")
    assert broker.watched()["777"].greeks is None
    broker.listen(0.02)
    [number] = streams.numbers.values()
    streams.w.tickOptionComputation(number, 83, 0, 0.25, 0.5, 5.0, 0.0, 0.01, 0.2, -0.1, 698.0)
    assert broker.watched()["777"].greeks == ModelGreeks(0.5, -0.1, 0.25, 698.0)
    streams.w.tickOptionComputation(number, 83, 0, -1, -2, -1, -1, -2, -2, -2, -1)
    assert broker.watched()["777"].greeks == ModelGreeks(None, None, None, None)


def test_an_option_on_a_future_is_asked_for_where_the_future_trades():
    assert known_option(5, "MCL.F", "FOP").exchange == "NYMEX"


def test_a_symbol_is_looked_up_once_and_then_known(wire, streams):
    def reply(w, req_id, contract, *_):
        for kind, number in (("STK", 7), ("OPT", 8)):  # a search can bring another kind with it
            found = Contract(
                conId=number, secType=kind, symbol="SPY", currency="USD", exchange="SMART",
                primaryExchange="ARCA",
            )  # fmt: skip
            details = ContractDetails(contract=found, longName="SPDR S&P 500", stockType="ETF")
            w.contractDetails(req_id, details)
        w.contractDetailsEnd(req_id)

    wire.replies["reqContractDetails"] = reply
    known = wire.broker.look_up(contract_for("SPY"))
    assert known == KnownContract(7, "STK", "SPY", "USD", "SMART", "ARCA", "SPDR S&P 500", "ETF")
    wire.sent.clear()
    wire.replies["reqHistoricalData"] = two_candles
    wire.broker.watch({"SPY": from_known(known)})
    assert len(wire.broker.bars(from_known(known), "1 D", "1 min")) == 2
    assert "reqContractDetails" not in names(wire)


def test_a_look_up_tells_a_refusal_from_a_late_answer(wire):
    wire.replies["reqContractDetails"] = known("ZZZZ", silent=["SPY"])
    with pytest.raises(BrokerRefused, match="recognise") as refused:
        wire.broker.look_up(contract_for("ZZZZ"))
    with pytest.raises(BrokerRefused, match="in time") as late:
        wire.broker.look_up(contract_for("SPY"))
    assert (refused.value.code, late.value.code) == (200, None)
    wire.replies["reqContractDetails"] = lambda w, req_id, *_: w.contractDetailsEnd(req_id)
    with pytest.raises(BrokerRefused, match="or none") as nothing:
        wire.broker.look_up(contract_for("SPY"))
    assert nothing.value.code == 200


def test_prices_are_let_go_even_while_tws_has_lost_ibkr(wire, streams):
    """TWS would go on sending them after it is back."""
    broker = wire.broker
    broker.watch(called("SPY"))
    wire.ib.wrapper.error(-1, 1100, "Connectivity between IBKR and TWS has been lost.", "")
    with pytest.raises(BrokerUnavailable):
        broker.watch({})
    assert names(wire).count("cancelMktData") == 1
    wire.ib.wrapper.error(-1, 1102, "Connectivity restored, data maintained.", "")
    assert broker.watched() == {}


def test_what_tws_says_during_a_history_request_is_not_about_the_price(wire, streams):
    def reply(w, req_id, *_):
        w.error(req_id, 10197, "No market data during competing live session", "")
        two_candles(w, req_id)

    broker = wire.broker
    broker.watch(called("SPY"))
    broker.listen(0.02)
    wire.replies["reqHistoricalData"] = reply
    with suppress(BrokerRefused):
        broker.bars(contract_for("SPY"), "1 D", "1 min")
    assert broker.watched()["SPY"].note is None


NINE_THIRTY = datetime(2026, 12, 23, 14, 30, tzinfo=UTC)


def candle(minute, close):
    when = str(int(NINE_THIRTY.timestamp()) + 60 * minute)
    return BarData(date=when, open=5, high=9, low=4, close=close, volume=7)


def two_candles(w, req_id, *_):
    for minute, close in enumerate((5, 6)):
        w.historicalData(req_id, candle(minute, close))
    w.historicalDataEnd(req_id, "", "")


def closes(broker, bar_size="1 min"):
    return [bar.close for bar in broker.kept_bars("SPY", bar_size)]


def keep(broker, bar_size="1 min"):
    broker.keep_bars("SPY", contract_for("SPY"), "1 D", bar_size)


def test_kept_candles_go_on_moving(wire):
    wire.replies["reqHistoricalData"] = two_candles
    broker = wire.broker
    keep(broker)
    keep(broker)
    [request] = [args for name, *args in wire.sent if name == "reqHistoricalData"]
    assert (request[2], request[3], request[4], request[8]) == ("", "1 D", "1 min", True)
    assert broker.kept_bars("SPY", "1 min") == broker.bars(contract_for("SPY"), "1 D", "1 min")
    wire.ib.wrapper.historicalDataUpdate(request[0], candle(1, 6.5))
    assert closes(broker) == [5, 6.5]
    wire.ib.wrapper.historicalDataUpdate(request[0], candle(2, 7))
    assert closes(broker) == [5, 6.5, 7]
    assert broker.kept_bars("SPY", "1 min")[-1].time == NINE_THIRTY.timestamp() + 120


@pytest.mark.parametrize(
    "symbol, kind, what",
    [("USDCAD", "CASH", "MIDPOINT"), ("MCL.F", "CONTFUT", "TRADES"), ("SPY", "STK", "TRADES")],
)
def test_history_asks_for_what_each_market_has(wire, symbol, kind, what):
    """A currency has no trades to show, only prices between bid and ask."""
    wire.replies["reqHistoricalData"] = two_candles
    wire.replies["reqHeadTimeStamp"] = lambda w, req_id, *_: w.headTimestamp(req_id, "1104534000")
    broker, contract = wire.broker, contract_for(symbol)
    assert len(broker.bars(contract, "1 D", "1 min")) == 2
    broker.keep_bars(symbol, contract, "1 D", "1 min")
    assert len(broker.kept_bars(symbol, "1 min")) == 2
    assert broker.earliest(contract) == date(2004, 12, 31)
    once, kept = [args for name, *args in wire.sent if name == "reqHistoricalData"]
    [first] = [args for name, *args in wire.sent if name == "reqHeadTimeStamp"]
    assert [(args[1].secType, args[5]) for args in (once, kept)] == [(kind, what)] * 2
    assert (first[1].secType, first[2]) == (kind, what)


def test_dropped_candles_are_cancelled_and_gone(wire):
    wire.replies["reqHistoricalData"] = two_candles
    broker = wire.broker
    keep(broker)
    keep(broker, "5 mins")
    broker.drop_bars("SPY", "1 min")
    broker.drop_bars("SPY", "1 min")
    broker.drop_bars("QQQ", "1 min")
    assert names(wire).count("cancelHistoricalData") == 1
    assert (closes(broker), closes(broker, "5 mins")) == ([], [5, 6])


def test_candles_that_were_refused_or_never_came_are_not_kept(wire):
    broker = wire.broker
    with pytest.raises(BrokerRefused, match="in time"):
        keep(broker)
    assert "cancelHistoricalData" in names(wire)
    wire.replies["reqHistoricalData"] = lambda w, req_id, *_: w.error(
        req_id, 162, "Historical Market Data Service error message:No market data permissions", ""
    )
    with pytest.raises(BrokerRefused, match="subscription"):
        keep(broker)
    wire.replies["reqHistoricalData"] = two_candles
    keep(broker)
    assert closes(broker) == [5, 6]


def test_candles_ibkr_stopped_say_why_and_can_be_asked_for_again(wire):
    wire.replies["reqHistoricalData"] = two_candles
    broker = wire.broker
    keep(broker)
    [number] = [args[0] for name, *args in wire.sent if name == "reqHistoricalData"]
    wire.ib.wrapper.error(number, 354, "Requested market data is not subscribed.", "")
    with pytest.raises(BrokerRefused, match="subscription"):
        broker.kept_bars("SPY", "1 min")
    keep(broker)
    assert closes(broker) == [5, 6]


def test_kept_candles_say_when_the_newest_are_left_out(wire):
    def reply(w, req_id, *_):
        two_candles(w, req_id)
        delayed_notice(wire, req_id, after=0.01)

    wire.replies["reqHistoricalData"] = reply
    keep(wire.broker)
    assert wire.broker.history_is_delayed and closes(wire.broker) == [5, 6]


@pytest.mark.parametrize("how", ["dropped", "forgotten"])
def test_prices_and_candles_from_a_lost_link_are_not_used(wire, streams, how):
    """TWS sends no more of them, and the last ones would look like new ones."""
    wire.replies["reqHistoricalData"] = two_candles
    broker = wire.broker
    broker.watch(called("SPY"))
    keep(broker)
    if how == "dropped":
        wire.drop()
    else:
        wire.ib.wrapper.error(-1, 1101, "Connectivity restored, data lost.", "")
    for ask in (
        broker.watched,
        lambda: broker.watch(called("SPY", "QQQ")),
        lambda: keep(broker),
        lambda: broker.kept_bars("SPY", "1 min"),
    ):
        with pytest.raises(BrokerUnavailable):
            ask()


def kept_number(wire):
    return next(args[0] for name, *args in wire.sent if name == "reqHistoricalData")


def test_what_tws_says_about_kept_candles_is_told_and_is_not_about_the_price(wire, streams):
    wire.replies["reqHistoricalData"] = two_candles
    broker = wire.broker
    broker.watch(called("SPY"))
    keep(broker)
    assert broker.bars_note("SPY", "1 min") is None
    wire.ib.wrapper.error(
        kept_number(wire), 10197, "No market data during competing live session", ""
    )
    assert broker.bars_note("SPY", "1 min") == OTHER_LOGIN
    assert broker.watched()["SPY"].note is None
    broker.drop_bars("SPY", "1 min")
    assert broker.bars_note("SPY", "1 min") is None and broker.watched()["SPY"].note is None


def test_what_tws_says_about_a_price_is_not_about_its_candles(wire, streams):
    wire.replies["reqHistoricalData"] = two_candles
    broker = wire.broker
    broker.watch(called("SPY"))
    broker.listen(0.02)
    keep(broker)
    streams.w.error(streams.numbers["SPY"], 10197, "No market data during a competing session", "")
    assert broker.watched()["SPY"].note == OTHER_LOGIN
    assert broker.bars_note("SPY", "1 min") is None


def test_history_that_is_refused_or_late_is_not_about_a_watched_price(wire, streams):
    broker = wire.broker
    broker.watch(called("SPY"))
    wire.replies["reqHistoricalData"] = lambda w, req_id, *_: w.error(
        req_id, 162, "Historical Market Data Service error message:No market data permissions", ""
    )
    with pytest.raises(BrokerRefused):
        broker.bars(contract_for("SPY"), "1 D", "1 day")
    wire.replies["reqHistoricalData"] = two_candles
    keep(broker)
    wire.ib.wrapper.error(kept_number(wire) + 1, 2188, "Historical data is delayed", "")
    assert broker.watched()["SPY"].note is None and broker.bars_note("SPY", "1 min") is None


def test_the_probe_follows_many_prices_and_moving_candles(wire, streams, monkeypatch):
    """The real Broker under the probe, with a second passing in no time."""
    broker, clock = wire.broker, [NINE_THIRTY + timedelta(hours=1, seconds=20)]
    monkeypatch.setattr(probe, "_now", lambda: clock[0])
    let_in = broker.listen

    def listen(seconds):
        clock[0] += timedelta(seconds=seconds)
        let_in(0.001)
        if clock[0].second == 5:
            bar = candle((clock[0] - NINE_THIRTY).seconds // 60, 7)
            wire.ib.wrapper.historicalDataUpdate(number(), bar)

    def number():
        return next(args[0] for name, *args in wire.sent if name == "reqHistoricalData")

    monkeypatch.setattr(broker, "listen", listen)
    wire.replies["reqHistoricalData"] = two_candles
    candles = probe._Candles(broker)
    status, says = probe._many_quotes(broker, candles, lambda _: None)
    assert (status, says) == (
        "PASS", "33 of 33 had a current price after 15 seconds. Delayed: 33."
    )  # fmt: skip
    assert names(wire).count("reqMktData") == names(wire).count("cancelMktData") == 33
    status, says = probe._moving_bars(candles, lambda _: None)
    assert status == "PASS" and "3 times" in says and "55 seconds before" in says
    assert names(wire).count("reqHistoricalData") == names(wire).count("cancelHistoricalData") == 1
