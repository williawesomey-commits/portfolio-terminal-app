import asyncio
import math
import socket
import threading
import time
import traceback
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import create_autospec

import pytest
from ib_async import (
    IB,
    AccountValue,
    BarData,
    BarDataList,
    CommissionReport,
    Contract,
    ContractDetails,
    Dividends,
    Event,
    Execution,
    Fill,
    MarketDataType,
    OptionChain,
    OptionComputation,
    OptionStrikes,
    PnL,
    PnLSingle,
    PortfolioItem,
    Position,
    RequestError,
    Ticker,
    util,
)

import invented
from app.broker import ibkr
from app.broker.ibkr import CUT_OFF, DROPPED, Broker, BrokerRefused, BrokerUnavailable
from app.engine.book import build, day_gap

ACCOUNT = "U1234567"


def qualify(*contracts):
    for c in contracts:
        c.conId = c.conId or 101
        c.primaryExchange = c.primaryExchange or "ARCA"
    return list(contracts)


@pytest.fixture
def ib():
    """An IB whose calls must match ib_async's real signatures."""
    fake = create_autospec(IB, instance=True)
    fake.errorEvent = Event("errorEvent")
    fake.waitOnUpdate.return_value = False
    fake.qualifyContracts.side_effect = qualify
    fake.managedAccounts.return_value = [ACCOUNT]
    return fake


@pytest.fixture
def broker(ib):
    b = Broker(ib)
    b.data_timeout = 0.02
    b.settle_time = b.notice_time = 0
    b.pnl_settle_time = 0.02
    return b


def bars_of(*bars):
    """Bars as ib_async returns them, with the number of the request they answer."""
    got = BarDataList(bars)
    got.reqId = 7
    return got


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# connecting


def test_nothing_listening_names_tws_in_one_sentence(ib, broker):
    ib.connect.side_effect = ConnectionRefusedError(61, "Connect call failed")
    with pytest.raises(BrokerUnavailable) as caught:
        broker.connect()
    message = str(caught.value)
    assert "TWS" in message and "IBKR Desktop" in message
    assert message.endswith(".") and message.count(". ") == 0
    assert "61" not in message and "Errno" not in message
    assert [c.args[1] for c in ib.connect.call_args_list] == [7496, 4001]


def test_every_connection_is_read_only(ib, broker):
    ib.connect.side_effect = [ConnectionRefusedError(), ib]
    assert broker.connect() == 4001
    for call in ib.connect.call_args_list:
        assert call.kwargs["readonly"] is True
        assert call.kwargs["clientId"] == 17
        assert call.args[0] == "127.0.0.1"


def test_the_first_port_that_answers_is_used(ib, broker):
    assert broker.connect() == 7496
    assert ib.connect.call_count == 1


def test_a_silent_tws_is_described_differently_from_a_closed_one(ib, broker):
    ib.connect.side_effect = [TimeoutError(), ConnectionRefusedError()]
    with pytest.raises(BrokerUnavailable, match="did not answer"):
        broker.connect()


def test_a_client_number_in_use_is_explained(ib, broker):
    def refuse(*_args, **_kwargs):
        ib.errorEvent.emit(-1, 326, "Unable to connect as the client id is already in use.", None)
        raise ConnectionError("Error 326")

    ib.connect.side_effect = refuse
    with pytest.raises(BrokerUnavailable, match="17"):
        broker.connect()


def test_tws_cut_off_from_ibkr_is_reported(ib, broker):
    def cut_off(*_args, **_kwargs):
        ib.errorEvent.emit(-1, 1100, "Connectivity between IB and the TWS has been lost.", None)

    ib.connect.side_effect = cut_off
    with pytest.raises(BrokerUnavailable, match="IBKR Desktop"):
        broker.connect()
    ib.disconnect.assert_called()


def test_a_connection_dropped_straight_away_is_explained(ib, broker):
    broker.settle_time = 1
    ib.waitOnUpdate.side_effect = ConnectionError("Socket disconnect")
    with pytest.raises(BrokerUnavailable):
        broker.connect()


def test_a_restored_link_is_not_reported_as_lost(ib, broker):
    def blip(*_args, **_kwargs):
        ib.errorEvent.emit(-1, 1100, "lost", None)
        ib.errorEvent.emit(-1, 1102, "restored", None)

    ib.connect.side_effect = blip
    assert broker.connect() == 7496


def test_real_ib_async_on_a_closed_port_prints_nothing(capfd):
    broker = Broker()
    with pytest.raises(BrokerUnavailable) as caught:
        broker.connect(ports=(free_port(), free_port()), timeout=2)
    assert caught.value.__context__ is None
    assert capfd.readouterr() == ("", "")


def test_real_ib_async_on_a_port_that_never_answers(capfd):
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen()
        with pytest.raises(BrokerUnavailable, match="did not answer"):
            Broker().connect(ports=(silent.getsockname()[1],), timeout=0.3)
    assert capfd.readouterr() == ("", "")


# account data


def test_settings_that_come_back_empty_are_a_refusal(ib, broker):
    ib.run.return_value = None  # what ib_async's types allow for a refusal
    with pytest.raises(BrokerRefused, match="wouldn't share"):
        broker.tws_settings()


def test_account_values_are_keyed_by_tag_and_currency(ib, broker):
    ib.accountValues.return_value = [
        AccountValue(ACCOUNT, "NetLiquidation", "1000.50", "CAD", ""),
        AccountValue(ACCOUNT, "Cushion", "0.9", "", ""),
        AccountValue(ACCOUNT, "NetLiquidation", "5", "CAD", "a model"),
    ]
    assert broker.account_values(ACCOUNT) == {
        ("NetLiquidation", "CAD"): "1000.50",
        ("Cushion", ""): "0.9",
    }
    ib.reqAccountUpdates.assert_called_once_with(ACCOUNT)


def test_an_account_is_only_asked_for_once_until_another_is(ib, broker):
    ib.accountValues.return_value = []
    ib.portfolio.return_value = []
    broker.account_values(ACCOUNT)
    broker.portfolio(ACCOUNT)
    broker.portfolio("U7654321")
    broker.portfolio(ACCOUNT)
    asked = [c.args[0] for c in ib.reqAccountUpdates.call_args_list]
    assert asked == [ACCOUNT, "U7654321", ACCOUNT]


def test_an_account_that_timed_out_is_asked_for_again(ib, broker):
    ib.portfolio.return_value = []
    ib.reqAccountUpdates.side_effect = [TimeoutError(), None]
    with pytest.raises(BrokerRefused):
        broker.portfolio(ACCOUNT)
    assert broker.portfolio(ACCOUNT) == []


def test_closed_positions_are_left_out(ib, broker):
    held = Position(ACCOUNT, Contract(conId=1), Decimal(5), Decimal(10))
    ib.reqPositions.return_value = [held, Position(ACCOUNT, Contract(conId=2), Decimal(0), None)]
    assert broker.positions() == [held]


def test_pnl_waits_for_numbers_then_cancels(ib, broker):
    live = PnL(ACCOUNT)
    ib.reqPnL.return_value = live

    def arrives(timeout=0):
        live.dailyPnL, live.unrealizedPnL, live.realizedPnL = -12.5, 0.0, 1.7976931348623157e308
        return True

    ib.waitOnUpdate.side_effect = arrives
    pnl = broker.pnl(ACCOUNT)
    assert (pnl.daily, pnl.unrealized, pnl.realized) == (-12.5, 0.0, None)
    ib.cancelPnL.assert_called_once_with(ACCOUNT)


def test_pnl_that_never_arrives_is_missing_and_does_not_hang(ib, broker):
    ib.reqPnL.return_value = PnL(ACCOUNT)
    pnl = broker.pnl(ACCOUNT)
    assert (pnl.daily, pnl.unrealized, pnl.realized) == (None, None, None)
    ib.cancelPnL.assert_called_once()


# one lost link among several


def on_own_thread(work):
    """Run it in a thread with its own event loop. Gives the thread, and what it raised."""
    problems = []

    def run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            work()
        except Exception as problem:
            problems.append(problem)
        finally:
            asyncio.set_event_loop(None)
            loop.close()

    thread = threading.Thread(target=run)
    thread.start()
    return thread, problems


def test_one_lost_link_does_not_stop_the_other_reader():
    listening, problems = on_own_thread(lambda: util.run(asyncio.sleep(0.3)))
    time.sleep(0.1)
    on_own_thread(lambda: IB().wrapper.connectionClosed())[0].join()
    listening.join()
    assert problems == []


def test_a_reader_still_hears_its_own_lost_link():
    def lose():
        ib = IB()
        util.getLoop().call_later(0.05, ib.wrapper.connectionClosed)
        util.run(asyncio.sleep(0.3))

    thread, problems = on_own_thread(lose)
    thread.join()
    assert [type(p) for p in problems] == [ConnectionError]


# holdings and running profit

TFSA = invented.TFSA.account


def row(account, con_id, symbol, quantity, price, average_cost, gain, **contract):
    """A line of TWS's portfolio. Shares carry a strike of 0 and a right of "0", as on TWS."""
    contract = {"secType": "STK", "currency": "USD", "right": "0"} | contract
    multiplier = Decimal(contract.get("multiplier") or 1)
    price = Decimal(str(price))
    return PortfolioItem(
        Contract(conId=con_id, symbol=symbol, **contract), Decimal(quantity), price,
        quantity * multiplier * price, Decimal(str(average_cost)), Decimal(gain), Decimal(0),
        account,
    )  # fmt: skip


def window(kind, net, cash, futures, interest, dividends, keep, spare, power):
    return {
        ("AccountReady", ""): "true",
        ("AccountType", ""): kind,
        ("NetLiquidation", "CAD"): net,
        ("NetLiquidationByCurrency", "BASE"): net,
        ("CashBalance", "BASE"): cash,
        ("CashBalance", "CAD"): "999",  # one currency's share of it, not the whole
        ("FuturesPNL", "BASE"): futures,
        ("AccruedCash", "BASE"): interest,
        ("AccruedDividend", "CAD"): dividends,
        ("MaintMarginReq", "CAD"): keep,
        ("ExcessLiquidity", "CAD"): spare,
        ("BuyingPower", "CAD"): power,
        ("ExchangeRate", "BASE"): "1.00",
        ("ExchangeRate", "CAD"): "1.00",
        ("ExchangeRate", "USD"): "1.40",
    }


class Tws:
    """TWS holding the invented book, behind a fake IB. Time passes only while someone waits."""

    def __init__(self, ib):
        self.ib, self.clock, self.on = ib, 1_000.0, None
        self.values = {
            ACCOUNT: window(
                "INDIVIDUAL", "11120.00", "2900.00", "100.00", "0.00", "0.00",
                "8896.00", "2224.00", "6700.00",
            ),
            TFSA: window(
                "Tax Free Savings Account", "9707.00", "1700.00", "0.00", "2.00", "5.00",
                "0.00", "1700.00", "1700.00",
            ),
        }  # fmt: skip
        self.rows = {
            ACCOUNT: [
                row(ACCOUNT, 1, "QLD", 100, 50, 45, 500),
                row(ACCOUNT, 2, "PTON", -50, 8, 10, 100),
                row(
                    ACCOUNT, 3, "QQQ", 1, 12, 1_000, 200, secType="OPT", multiplier="100",
                    lastTradeDateOrContractMonth="20270319", strike=500.0, right="C",
                ),
            ],
            TFSA: [row(TFSA, 4, "XIU", 200, 40, 38, 400, currency="CAD")],
        }  # fmt: skip
        self.names = {
            1: ("PROSHARES ULTRA QQQ", "ETF"),
            2: ("PELOTON INTERACTIVE INC", "COMMON"),
            3: ("INVESCO QQQ TRUST SERIES 1", ""),
            4: ("ISHARES S&P/TSX 60 INDEX ETF", "ETF"),
        }
        # An account's day by its number, and a holding's day and value by its contract id.
        self.day = {ACCOUNT: 168.0, TFSA: 20.0}
        self.profit = {
            1: (100.0, 5_000.0), 2: (-10.0, -400.0), 3: (30.0, 1_200.0), 4: (20.0, 8_000.0),
        }  # fmt: skip
        self.sent = {}  # the windows as TWS last sent them
        self.fills = []
        ib.managedAccounts.return_value = [ACCOUNT, TFSA]
        ib.isConnected.return_value = True
        ib.reqAccountUpdates.side_effect = self.move
        ib.accountValues.side_effect = lambda account: [
            AccountValue(account, tag, value, currency, "")
            for (tag, currency), value in self.sent[account][0].items()
        ]
        ib.portfolio.side_effect = lambda account: list(self.sent.get(account, ({}, []))[1])
        ib.reqPnL.side_effect = lambda account: PnL(account, dailyPnL=self.day[account])
        ib.reqPnLSingle.side_effect = self.follow
        ib.reqContractDetails.side_effect = self.describe
        ib.reqExecutions.side_effect = lambda _filter: list(self.fills)
        ib.waitOnUpdate.side_effect = self.wait

    def move(self, account):
        """TWS sends the whole window again, as new objects."""
        self.sent[account] = dict(self.values[account]), [
            PortfolioItem(*(getattr(r, name) for name in r.__slots__)) for r in self.rows[account]
        ]

    def follow(self, account, _model, con_id):
        day, value = self.profit.get(con_id, (None, None))
        return PnLSingle(account, "", con_id, dailyPnL=day, value=value)

    def describe(self, contract):
        name, stock_type = self.names[contract.conId]
        return [ContractDetails(longName=name, stockType=stock_type)]

    def wait(self, timeout=0):
        self.clock += timeout
        return False

    def monotonic(self):
        return self.clock

    def moves(self):
        return [c.args[0] for c in self.ib.reqAccountUpdates.call_args_list]


@pytest.fixture
def tws(ib, monkeypatch):
    fake = Tws(ib)
    monkeypatch.setattr(ibkr, "time", fake)
    return fake


@pytest.fixture
def reader(ib, tws):
    """A broker as the app sets it, following both accounts long enough to trust the profit."""
    b = Broker(ib)
    for account in (ACCOUNT, TFSA):
        b.follow_profit(account)
    b.listen(b.pnl_settle_time)
    return b


def only(tws, account, *rows):
    """The account holds these and nothing else, named after their symbols."""
    tws.rows[account] = list(rows)
    tws.names |= {r.contract.conId: (r.contract.symbol, "") for r in rows}


def fill(con_id, side, shares, when, account=ACCOUNT, kind="OPT"):
    execution = Execution(acctNumber=account, side=side, shares=Decimal(shares), time=when)
    # Fill.time is when the message came, which is not when the trade was made.
    return Fill(Contract(conId=con_id, secType=kind), execution, None, datetime.now(UTC))


def test_the_invented_book_comes_back_whole(reader):
    assert (reader.facts(ACCOUNT), reader.facts(TFSA)) == invented.ACCOUNTS


def test_the_cost_of_an_option_is_for_one_unit(reader):
    [option] = [h for h in reader.facts(ACCOUNT).holdings if h.kind == "OPT"]
    assert (option.cost, option.multiplier) == (10, 100)


def test_an_account_that_is_not_ready_has_no_facts(ib, tws):
    tws.values[ACCOUNT]["AccountReady", ""] = "false"
    assert Broker(ib).facts(ACCOUNT) is None


@pytest.mark.parametrize(
    "needed",
    [
        ("NetLiquidation", "CAD"),
        ("CashBalance", "BASE"),
        ("FuturesPNL", "BASE"),
        ("AccruedCash", "BASE"),
        ("AccruedDividend", "CAD"),
    ],
)
def test_a_needed_value_that_is_missing_is_never_zero(ib, tws, needed):
    del tws.values[ACCOUNT][needed]
    assert Broker(ib).facts(ACCOUNT) is None


def test_margin_figures_that_are_missing_are_none(ib, tws):
    for tag in ("MaintMarginReq", "ExcessLiquidity", "BuyingPower"):
        del tws.values[ACCOUNT][tag, "CAD"]
    facts = Broker(ib).facts(ACCOUNT)
    assert (facts.keep, facts.spare, facts.power, facts.selling) == (None, None, None, False)


def test_ibkr_may_sell_when_nothing_is_spare(ib, tws):
    tws.values[ACCOUNT]["ExcessLiquidity", "CAD"] = "-0.01"
    assert Broker(ib).facts(ACCOUNT).selling


def test_an_account_type_the_app_does_not_know(ib, tws):
    tws.values[ACCOUNT]["AccountType", ""] = "CORPORATION"
    assert Broker(ib).facts(ACCOUNT).kind is None


def test_an_account_kept_in_us_dollars_is_refused_in_one_sentence(ib, tws):
    del tws.values[ACCOUNT]["NetLiquidation", "CAD"]
    tws.values[ACCOUNT]["NetLiquidation", "USD"] = "5"
    with pytest.raises(BrokerRefused) as caught:
        Broker(ib).facts(ACCOUNT)
    assert str(caught.value) == (
        "The app adds accounts up in Canadian dollars, "
        "and one of yours is kept in another currency."
    )


def test_cash_in_the_portfolio_is_left_out_because_the_balance_has_it(ib, tws):
    tws.rows[ACCOUNT].append(row(ACCOUNT, 5, "USD", 1_000, 1.4, 1.4, 0, secType="CASH"))
    broker = Broker(ib)
    broker.follow_profit(ACCOUNT)
    assert [h.con_id for h in broker.facts(ACCOUNT).holdings] == [1, 2, 3]
    assert 5 not in [c.args[2] for c in ib.reqPnLSingle.call_args_list]


def test_symbols_are_written_as_the_app_writes_them(ib, tws):
    dated = {"lastTradeDateOrContractMonth": "20270319", "multiplier": "100"}
    option = dated | {"strike": 50.0, "right": "C"}
    only(
        tws, ACCOUNT,
        row(ACCOUNT, 1, "XIU", 1, 1, 1, 0, currency="CAD"),
        row(ACCOUNT, 2, "XIU", 1, 1, 1, 0, currency="CAD", secType="OPT", **option),
        row(ACCOUNT, 3, "MCL", 1, 1, 1, 0, secType="FUT", **dated),
        row(ACCOUNT, 4, "MCL", 1, 1, 1, 0, secType="FOP", **option),
        row(ACCOUNT, 5, "BRK B", 1, 1, 1, 0),
    )  # fmt: skip
    holdings = Broker(ib).facts(ACCOUNT).holdings
    assert [h.symbol for h in holdings] == ["XIU.TO", "XIU.TO", "MCL.F", "MCL.F", "BRK.B"]
    future = holdings[2]
    assert (future.expiry, future.strike, future.right) == (date(2027, 3, 19), None, None)


def test_a_holding_without_a_price_is_missing_not_worth_nothing(ib, tws):
    only(tws, ACCOUNT, row(ACCOUNT, 1, "QLD", 100, 0, 45, -4_500))
    [h] = Broker(ib).facts(ACCOUNT).holdings
    assert (h.quantity, h.price, h.value, h.gain, h.cost) == (100, None, None, None, 45)


def test_an_option_can_be_worth_nothing(ib, tws):
    option = {"secType": "OPT", "multiplier": "100", "strike": 9.0, "right": "C"}
    option |= {"lastTradeDateOrContractMonth": "20261231"}
    only(tws, ACCOUNT, row(ACCOUNT, 3, "PTON", 2, 0, 50, -100, **option))
    [h] = Broker(ib).facts(ACCOUNT).holdings
    assert (h.price, h.value, h.gain, h.cost) == (0, 0, -100, 0.5)

    unknown = row(ACCOUNT, 3, "PTON", 2, -1, 50, -100, **option)
    without = row(ACCOUNT, 3, "PTON", 0, 0, 50, 0, **option)
    unsure = replace(without, position=Decimal(2), marketValue=Decimal(30))
    for wrong in (unknown, without, unsure):
        only(tws, ACCOUNT, wrong)
        [h] = Broker(ib).facts(ACCOUNT).holdings
        assert (h.price, h.value, h.gain) == (None, None, None)


def test_a_new_profit_feed_is_not_trusted_yet(ib, tws):
    broker = Broker(ib)
    broker.follow_profit(ACCOUNT)
    broker.listen(1)
    facts = broker.facts(ACCOUNT)
    assert facts.day is None and [h.day for h in facts.holdings] == [None] * 3
    broker.listen(broker.pnl_settle_time)
    facts = broker.facts(ACCOUNT)
    assert facts.day == 168 and [h.day for h in facts.holdings] == [100, -10, 30]


def test_profit_is_the_latest_even_when_the_window_is_a_copy(ib, tws):
    live = PnL(ACCOUNT, dailyPnL=1.0)
    ib.reqPnL.side_effect = lambda account: live
    broker = Broker(ib)
    broker.follow_profit(ACCOUNT)
    broker.listen(5)
    assert broker.facts(ACCOUNT).day == 1
    live.dailyPnL = 2.0
    assert broker.facts(ACCOUNT).day == 2
    live.dailyPnL = 1.7976931348623157e308
    assert broker.facts(ACCOUNT).day is None
    assert tws.moves() == [ACCOUNT]


def test_following_twice_asks_once(ib, reader):
    reader.follow_profit(ACCOUNT)
    assert ib.reqPnL.call_count == 2 and ib.reqPnLSingle.call_count == 4
    ib.cancelPnLSingle.assert_not_called()


def test_a_holding_that_goes_has_its_feed_cancelled(ib, tws, reader):
    del tws.rows[ACCOUNT][1]
    reader.listen(16)
    reader.follow_profit(ACCOUNT)
    ib.cancelPnLSingle.assert_called_once_with(ACCOUNT, "", 2)
    reader.follow_profit(ACCOUNT)
    ib.cancelPnLSingle.assert_called_once()


def test_an_account_that_is_not_ready_keeps_its_feeds(ib, tws, reader):
    tws.values[ACCOUNT]["AccountReady", ""] = "false"
    tws.rows[ACCOUNT] = []
    reader.listen(16)
    reader.follow_profit(ACCOUNT)
    ib.cancelPnLSingle.assert_not_called()


def test_two_accounts_move_the_window_twice_in_14_seconds(ib, tws):
    broker = Broker(ib)
    for _ in range(14):
        broker.listen(1)
        for account in (ACCOUNT, TFSA):
            broker.follow_profit(account)
            broker.facts(account)
    assert tws.moves() == [ACCOUNT, TFSA]
    broker.listen(3)
    broker.facts(ACCOUNT)
    assert tws.moves() == [ACCOUNT, TFSA, ACCOUNT]


def test_fills_become_openings_for_their_own_account(ib, tws):
    traded = datetime(2026, 12, 21, 15, 30, 42, 7, tzinfo=UTC)
    tws.fills = [
        fill(3, "BOT", 2, traded),
        fill(9, "SLD", 1, traded),
        fill(0, "BOT", 1, traded, kind="BAG"),
        fill(4, "BOT", 200, traded, account=TFSA, kind="STK"),
    ]
    broker = Broker(ib)
    minute = datetime(2026, 12, 21, 10, 30, tzinfo=ibkr.NEW_YORK)
    openings = broker.facts(ACCOUNT).openings
    assert openings == (invented.Opening(3, minute, 2), invented.Opening(9, minute, -1))
    assert all(o.minute.tzinfo is ibkr.NEW_YORK for o in openings)
    assert broker.facts(TFSA).openings == (invented.Opening(4, minute, 200),)


def test_fills_are_asked_for_once_a_minute(ib, tws):
    broker = Broker(ib)
    for _ in range(59):
        broker.facts(ACCOUNT)
        broker.facts(TFSA)
        broker.listen(1)
    assert ib.reqExecutions.call_count == 1
    broker.listen(2)
    broker.facts(ACCOUNT)
    assert ib.reqExecutions.call_count == 2


def test_traded_today_is_since_the_last_session_began(ib, tws, monkeypatch):
    """On a Sunday the changes shown are Friday's, so Friday's trades count."""
    friday = date(2026, 12, 18)
    monkeypatch.setattr(ibkr, "session_day", lambda now: friday)
    tws.fills = [
        fill(1, "BOT", 1, datetime(2026, 12, 18, 15, tzinfo=UTC), kind="STK"),
        fill(2, "SLD", 1, datetime(2026, 12, 17, 15, tzinfo=UTC), kind="STK"),
        fill(3, "BOT", 1, datetime(2026, 12, 18, 15, tzinfo=UTC), account=TFSA),
    ]
    holdings = Broker(ib).facts(ACCOUNT).holdings
    assert [h.con_id for h in holdings if h.traded_today] == [1]


def test_what_todays_trades_cost_with_their_fees(ib, tws, monkeypatch):
    monkeypatch.setattr(ibkr, "session_day", lambda now: date(2026, 12, 18))
    now = datetime(2026, 12, 18, 15, tzinfo=UTC)

    def priced(con_id, side, shares, price, fee=None, currency="USD", when=now, kind="STK"):
        made = fill(con_id, side, shares, when, kind=kind)
        made.execution.price = price
        report = CommissionReport(commissionAndFees=fee, currency=currency)
        return replace(made, commissionReport=report)

    tws.fills = [
        priced(1, "BOT", 100, 51, Decimal(1)),
        priced(1, "SLD", 40, 52, Decimal(2)),
        priced(1, "BOT", 7, 50, when=now - timedelta(days=1)),
        priced(2, "SLD", 10, 8, Decimal(3), currency="CAD"),  # its fee is left out
        priced(3, "BOT", 1, 12, kind="OPT"),
    ]
    held = {h.con_id: (h.quantity_today, h.paid_today) for h in Broker(ib).facts(ACCOUNT).holdings}
    assert held == {1: (60, 5_100 - 2_080 + 3), 2: (-10, -80), 3: (1, 1_200)}
    assert [h.paid_today for h in Broker(ib).facts(TFSA).holdings] == [None]


FRIDAY = date(2026, 12, 18)


@pytest.fixture
def friday(monkeypatch):
    """Makes it Friday's session, and gives a moment in it."""
    monkeypatch.setattr(ibkr, "session_day", lambda now: FRIDAY)
    return datetime(2026, 12, 18, 17, tzinfo=UTC)


def judged(broker, account=ACCOUNT):
    """Whether the account's day is held against its holdings'."""
    facts = broker.facts(account)
    return not facts.closed_today and day_gap(facts) is not None


def next_reading(broker):
    """Once TWS's window and its list of trades are both too old to use again."""
    broker.listen(61)
    for account in (ACCOUNT, TFSA):
        broker.follow_profit(account)
    broker.listen(broker.pnl_settle_time)


def test_a_holding_sold_whole_takes_its_day_with_it(tws, reader, friday):
    """Sold up US$100, which stays in the account's day and leaves the holdings'."""
    assert judged(reader)
    del tws.rows[ACCOUNT][0]
    tws.values[ACCOUNT]["CashBalance", "BASE"] = "9900.00"
    reader.listen(16)
    reader.follow_profit(ACCOUNT)
    assert not judged(reader) and judged(reader, TFSA)  # before the trade itself has come
    assert build([reader.facts(ACCOUNT)], invented.TODAY).account["doubts"] == []
    tws.fills = [fill(1, "SLD", 100, friday, kind="STK")]
    next_reading(reader)
    assert not judged(reader) and judged(reader, TFSA)
    assert not judged_after_a_new_connection(reader)


def judged_after_a_new_connection(broker):
    broker.connect()
    next_reading(broker)
    return judged(broker)


def test_a_holding_that_went_without_a_trade_counts_too(tws, reader, friday):
    """As an option does when it expires."""
    del tws.rows[ACCOUNT][2]
    next_reading(reader)
    next_reading(reader)
    assert not judged(reader)


def test_a_holding_sold_in_part_is_still_judged(tws, reader, friday):
    tws.rows[ACCOUNT][0] = row(ACCOUNT, 1, "QLD", 40, 50, 45, 200)
    tws.fills = [fill(1, "SLD", 60, friday, kind="STK")]
    next_reading(reader)
    assert judged(reader)


def test_a_holding_opened_and_closed_the_same_day_counts(tws, reader, friday):
    tws.fills = [fill(9, "BOT", 1, friday), fill(9, "SLD", 1, friday)]
    next_reading(reader)
    assert not judged(reader) and judged(reader, TFSA)


@pytest.mark.parametrize("kind", ["CASH", "BAG"])
def test_a_currency_exchange_or_a_spreads_own_row_closes_nothing(tws, reader, friday, kind):
    tws.fills = [fill(9, "BOT", 1_000, friday, kind=kind)]
    next_reading(reader)
    assert judged(reader)


def test_the_next_session_is_judged_again(tws, reader, friday, monkeypatch):
    del tws.rows[ACCOUNT][0]
    tws.fills = [fill(1, "SLD", 100, friday, kind="STK")]
    next_reading(reader)
    assert not judged(reader)
    monkeypatch.setattr(ibkr, "session_day", lambda now: date(2026, 12, 21))
    assert judged(reader)


def test_names_are_asked_for_once_and_a_refusal_leaves_them_empty(ib, tws):
    def refuse_one(contract):
        if contract.conId == 2:
            raise RequestError(9, 200, "No security definition has been found")
        return tws.describe(contract)

    ib.reqContractDetails.side_effect = refuse_one
    broker = Broker(ib)
    for _ in range(3):
        facts = broker.facts(ACCOUNT)
        broker.listen(20)
    assert (facts.holdings[1].long_name, facts.holdings[1].stock_type) == ("", "")
    assert facts.holdings[0].long_name == "PROSHARES ULTRA QQQ"
    assert ib.reqContractDetails.call_count == 3


def slow_names(ib, tws, *slow):
    """TWS takes 20 seconds not to answer about these. Gives the list of names asked for."""
    asked = []

    def describe(contract):
        asked.append(contract.conId)
        if contract.conId in slow:
            tws.clock += 20
            raise TimeoutError
        return tws.describe(contract)

    ib.reqContractDetails.side_effect = describe
    return asked


def test_a_name_that_timed_out_is_asked_for_again_and_put_right(ib, tws):
    only(tws, ACCOUNT, row(ACCOUNT, 1, "CONL", 100, 50, 45, 500))
    tws.names[1] = ("GRANITESHARES 2X LONG COIN", "ETF")
    asked = slow_names(ib, tws, 1)
    broker = Broker(ib)
    facts = broker.facts(ACCOUNT)
    assert (facts.holdings[0].long_name, facts.holdings[0].stock_type) == ("", "")
    assert build([facts], invented.TODAY).account["uncounted"] == ["CONL"]
    ib.reqContractDetails.side_effect = tws.describe
    broker.listen(broker.name_wait - 1)
    assert broker.facts(ACCOUNT).holdings[0].long_name == "" and asked == [1]
    broker.listen(2)
    [h] = broker.facts(ACCOUNT).holdings
    assert (h.long_name, h.stock_type) == ("GRANITESHARES 2X LONG COIN", "ETF")


def test_an_empty_answer_about_a_name_is_not_remembered(ib, tws):
    ib.reqContractDetails.side_effect = lambda contract: []
    broker = Broker(ib)
    assert broker.facts(ACCOUNT).holdings[0].long_name == ""
    ib.reqContractDetails.side_effect = tws.describe
    broker.listen(broker.name_wait + 1)
    assert broker.facts(ACCOUNT).holdings[0].long_name == "PROSHARES ULTRA QQQ"


def test_slow_names_hold_up_one_turn_a_minute_and_no_other_name(ib, tws):
    asked = slow_names(ib, tws, 1, 2)
    broker = Broker(ib)
    turns = []

    def turn():
        """Both accounts' long names, after noting how long it took."""
        broker.listen(1)
        before = tws.clock
        facts = [broker.facts(account) for account in (ACCOUNT, TFSA)]
        turns.append(tws.clock - before)
        return [h.long_name for a in facts for h in a.holdings]

    turn()
    others = ["INVESCO QQQ TRUST SERIES 1", "ISHARES S&P/TSX 60 INDEX ETF"]
    assert turn() == ["", "", *others]
    for _ in range(200):
        turn()
    assert turns[0] == 40 and max(turns[1:]) == 20
    assert asked == [1, 2, 3, 4, 1, 2, 1]  # in turn, a minute apart


def test_a_dropped_link_is_unavailable(ib, reader):
    ib.isConnected.return_value = False
    for ask in (lambda: reader.listen(1), lambda: reader.facts(ACCOUNT)):
        with pytest.raises(BrokerUnavailable) as caught:
            ask()
        assert str(caught.value) == DROPPED


def test_a_link_that_drops_while_listening_is_unavailable(ib, reader):
    ib.waitOnUpdate.side_effect = ConnectionError("Socket disconnect")
    with pytest.raises(BrokerUnavailable, match="lost"):
        reader.listen(1)


def test_a_login_elsewhere_ends_the_listening(ib, tws, reader):
    def taken(timeout=0):
        ib.errorEvent.emit(-1, 1100, "Connectivity between IB and the TWS has been lost.", None)
        return tws.wait(0.1)

    ib.waitOnUpdate.side_effect = taken
    with pytest.raises(BrokerUnavailable) as caught:
        reader.listen(1)
    assert str(caught.value) == CUT_OFF


def test_feeds_that_died_while_the_link_was_down_are_not_used(ib, reader):
    """1101 is "restored, data lost": TWS has forgotten what was asked, and would send no more."""
    ib.errorEvent.emit(-1, 1100, "lost", None)
    ib.errorEvent.emit(-1, 1101, "restored, data lost", None)
    with pytest.raises(BrokerUnavailable):
        reader.listen(1)


def test_a_link_that_came_back_whole_goes_on(ib, reader):
    ib.errorEvent.emit(-1, 1100, "lost", None)
    ib.errorEvent.emit(-1, 1102, "restored, data maintained", None)
    reader.listen(1)
    assert reader.facts(ACCOUNT).day == 168


def test_nothing_is_remembered_from_an_earlier_connection(ib, tws, reader):
    reader.facts(ACCOUNT)
    ib.reqPnL.reset_mock()
    reader.connect()
    assert reader.facts(ACCOUNT).day is None
    assert tws.moves()[-1] == ACCOUNT and len(tws.moves()) == 3
    assert ib.reqExecutions.call_count == 2
    reader.follow_profit(ACCOUNT)
    ib.reqPnL.assert_called_once_with(ACCOUNT)


def test_prices_and_candles_are_not_remembered_from_an_earlier_connection(ib, broker):
    with_ticker(ib, last=9.5)
    ib.reqHistoricalData.return_value = bars_of(BarData(date=date(2026, 12, 23), close=5))
    spy = ibkr.contract_for("SPY")
    broker.watch({"SPY": spy})
    broker.keep_bars("SPY", spy, "1 D", "1 min")
    assert broker.watched()["SPY"].last == 9.5 and len(broker.kept_bars("SPY", "1 min")) == 1
    broker.connect()
    assert broker.watched() == {} and broker.kept_bars("SPY", "1 min") == []
    broker.watch({"SPY": spy})
    broker.keep_bars("SPY", spy, "1 D", "1 min")
    assert ib.reqMktData.call_count == ib.reqHistoricalData.call_count == 2


def test_a_watched_price_with_no_values_is_none_not_a_number(ib, broker):
    with_ticker(ib, bid=math.nan, ask=-1, last=0, close=1.7976931348623157e308, volume=-1)
    broker.watch({"SPY": ibkr.contract_for("SPY")})
    assert broker.watched() == {"SPY": ibkr.QuoteValues()}


# quotes


def with_ticker(ib, **fields):
    ticker = Ticker(contract=Contract(conId=101), **fields)
    ib.reqMktData.return_value = ticker
    return ticker


def test_a_quote_with_no_values_is_none_not_a_number(ib, broker):
    with_ticker(ib, bid=math.nan, ask=-1, last=0, close=1.7976931348623157e308, volume=-1)
    q = broker.quote(ibkr.contract_for("SPY"))
    assert (q.bid, q.ask, q.last, q.close, q.volume, q.kind) == (None,) * 6
    ib.cancelMktData.assert_called_once()


def test_a_quote_says_whether_it_is_live_or_delayed(ib, broker):
    with_ticker(ib, bid=1.5, ask=1.75, last=1.6, marketDataType=MarketDataType.DELAYED)
    q = broker.quote(ibkr.contract_for("SPY"))
    assert (q.bid, q.ask, q.last, q.kind) == (1.5, 1.75, 1.6, "Delayed")


def refuse_with(ib, code, text, about=None):
    """TWS's refusal of the price just asked for, or of something else."""

    def refuse(timeout=0):
        ib.errorEvent.emit(7, code, text, about or ib.reqMktData.call_args.args[0])
        return True

    ib.waitOnUpdate.side_effect = refuse


def test_a_quote_without_a_subscription_says_so(ib, broker):
    with_ticker(ib)
    refuse_with(ib, 354, "Requested market data is not subscribed.")
    with pytest.raises(BrokerRefused, match="subscription") as caught:
        broker.quote(ibkr.contract_for("SPY"))
    assert caught.value.code == 354
    assert ib.waitOnUpdate.call_count == 1  # no point waiting out the clock


def test_another_symbols_error_does_not_fail_this_quote(ib, broker):
    with_ticker(ib)
    refuse_with(ib, 354, "Requested market data is not subscribed.", Contract(conId=999))
    assert broker.quote(ibkr.contract_for("SPY")).last is None


def test_dividends_fall_back_to_the_listing_exchange(ib, broker):
    smart = Ticker(contract=Contract(conId=101), last=10.0)
    direct = Ticker(
        contract=Contract(conId=101),
        dividends=Dividends(1.0, 1.2, date(2027, 3, 19), 0.3),
    )
    ib.reqMktData.side_effect = [smart, direct]
    q = broker.quote(ibkr.contract_for("SPY"), "456")
    assert (q.last, q.next_dividend_date, q.next_dividend) == (10.0, date(2027, 3, 19), 0.3)
    assert [c.args[0].exchange for c in ib.reqMktData.call_args_list] == ["SMART", "ARCA"]


def test_a_failed_dividend_retry_keeps_the_quote(ib, broker):
    ticker = with_ticker(ib, last=10.0)

    def second_time_refused(contract, *_args):
        if contract.exchange != "SMART":
            ib.errorEvent.emit(7, 200, "No security definition", contract)
            return Ticker(contract=contract)
        return ticker

    ib.reqMktData.side_effect = second_time_refused
    q = broker.quote(ibkr.contract_for("SPY"), "456")
    assert (q.last, q.next_dividend_date) == (10.0, None)


def test_an_unfamiliar_refusal_is_quoted_with_accounts_masked(ib, broker):
    ib.reqExecutions.side_effect = RequestError(5, 399, f"Something about {ACCOUNT}")
    with pytest.raises(BrokerRefused, match=r'code 399.*"Something about U\*\*\*4567"'):
        broker.fills()


def test_a_continuous_future_is_quoted_through_its_front_month(ib, broker):
    with_ticker(ib, last=1.0)
    broker.quote(ibkr.contract_for("/MNQ"))
    asked = ib.reqMktData.call_args.args[0]
    assert (asked.secType, asked.conId, asked.exchange) == ("", 101, "CME")


def test_an_unknown_symbol_is_a_plain_refusal(ib, broker):
    ib.qualifyContracts.side_effect = RequestError(3, 200, "No security definition has been found")
    with pytest.raises(BrokerRefused, match="does not recognise"):
        broker.quote(ibkr.contract_for("ZZZZ"))
    ib.qualifyContracts.side_effect = None
    ib.qualifyContracts.return_value = [None]
    with pytest.raises(BrokerRefused, match="more than one"):
        broker.quote(ibkr.contract_for("ZZZZ"))


# options


def option_ib(ib, today):
    soon, later = (f"{today + timedelta(days=n):%Y%m%d}" for n in (7, 30))
    with_ticker(ib, last=101.0)
    ib.reqSecDefOptParams.return_value = [
        OptionChain("SMART", 101, "SPY", "100", ["20200117", soon, later], [90.0, 100.0, 105.0]),
    ]
    ib.reqOptionStrikes.return_value = [
        OptionStrikes(later, "SPY", Decimal(100), 101, (90.0, 100.0, 105.0))
    ]
    return later


def test_option_sample_picks_a_listed_strike_near_the_price(ib, broker):
    later = option_ib(ib, date.today())
    stock_ticker = ib.reqMktData.return_value
    greeks = OptionComputation(0, impliedVol=0.2, delta=0.5, theta=-0.1, undPrice=101.0)
    option_ticker = Ticker(contract=Contract(conId=101), modelGreeks=greeks)
    ib.reqMktData.side_effect = [stock_ticker, option_ticker]
    g = broker.option_sample()
    assert (g.delta, g.implied_vol, g.theta, g.gamma) == (0.5, 0.2, -0.1, None)
    assert (g.strike, f"{g.expiry:%Y%m%d}") == (100.0, later)
    asked = ib.reqMktData.call_args.args[0]
    assert (asked.secType, asked.right, asked.strike) == ("OPT", "C", 100.0)


def test_option_sample_without_greeks_is_missing(ib, broker):
    option_ib(ib, date.today())
    g = broker.option_sample()
    assert g.delta is None and g.implied_vol is None


# history


def test_bars_have_utc_times_and_missing_prices(ib, broker):
    ib.reqHistoricalData.return_value = bars_of(
        BarData(date=date(2026, 12, 23), open=Decimal(1), high=Decimal(3), low=Decimal(1),
                close=Decimal(2), volume=Decimal(0)),
        BarData(date=datetime(2026, 12, 23, 14, 30, tzinfo=UTC), close=None, volume=Decimal(-1)),
    )
    day, intraday = broker.bars(ibkr.contract_for("SPY"), "2 D", "1 day")
    assert day.time == int(datetime(2026, 12, 23, tzinfo=UTC).timestamp())
    assert (day.open, day.high, day.low, day.close, day.volume) == (1.0, 3.0, 1.0, 2.0, 0.0)
    assert intraday.time == int(datetime(2026, 12, 23, 14, 30, tzinfo=UTC).timestamp())
    assert intraday.close is None and intraday.volume is None


@pytest.mark.parametrize("what", ["TRADES", "ADJUSTED_LAST"])
def test_bars_always_end_now(ib, broker, what):
    ib.reqHistoricalData.return_value = bars_of()
    broker.bars(ibkr.contract_for("/MNQ"), "1 Y", "1 day", what=what)
    assert ib.reqHistoricalData.call_args.kwargs["endDateTime"] == ""
    assert ib.reqHistoricalData.call_args.kwargs["whatToShow"] == what


def test_refused_history_is_not_an_empty_list(ib, broker):
    ib.reqHistoricalData.side_effect = RequestError(
        4, 162, "Historical Market Data Service error message:No market data permissions for TSE STK"
    )
    with pytest.raises(BrokerRefused, match="subscription"):
        broker.bars(ibkr.contract_for("XIC.TO"), "1 Y", "1 day")


def test_a_refusal_does_not_carry_the_original_message(ib, broker):
    ib.reqAccountUpdates.side_effect = RequestError(5, 162, f"no permission for {ACCOUNT}")
    with pytest.raises(BrokerRefused) as caught:
        broker.portfolio(ACCOUNT)
    assert ACCOUNT not in "".join(traceback.format_exception(caught.value))


def test_history_that_times_out_says_so(ib, broker):
    ib.reqHistoricalData.side_effect = TimeoutError()
    with pytest.raises(BrokerRefused, match="did not answer in time"):
        broker.bars(ibkr.contract_for("SPY"), "1 Y", "1 day")


def test_a_dropped_connection_is_unavailable(ib, broker):
    ib.reqExecutions.side_effect = ConnectionError("Not connected")
    with pytest.raises(BrokerUnavailable):
        broker.fills()


def test_earliest_date(ib, broker):
    ib.reqHeadTimeStamp.return_value = datetime(1993, 1, 29, 14, 30, tzinfo=UTC)
    assert broker.earliest(ibkr.contract_for("SPY")) == date(1993, 1, 29)


# naming symbols


def test_contract_names():
    spy, xic, mnq = (ibkr.contract_for(s) for s in ("spy", "XIC.TO", "/MNQ"))
    assert (spy.symbol, spy.exchange, spy.currency) == ("SPY", "SMART", "USD")
    assert (xic.symbol, xic.primaryExchange, xic.currency) == ("XIC", "TSE", "CAD")
    assert (mnq.secType, mnq.symbol, mnq.exchange) == ("CONTFUT", "MNQ", "CME")
    with pytest.raises(BrokerRefused, match="/ZZZ"):
        ibkr.contract_for("/ZZZ")
