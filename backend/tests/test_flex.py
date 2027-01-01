import logging
import traceback
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

import pytest

from app import secrets
from app.broker import flex
from app.broker.flex import FlexAccount, FlexClient, FlexError, FlexTrade, Flow

TOKEN = "111122223333444455556666"
FIXTURES = Path(__file__).parent / "fixtures"
ACTIVITY = (FIXTURES / "flex_activity.xml").read_bytes()
CONFIRMS = (FIXTURES / "flex_confirms.xml").read_bytes()

SENT = b"<FlexStatementResponse><Status>Success</Status><ReferenceCode>987</ReferenceCode><url>https://elsewhere.example/</url></FlexStatementResponse>"


def failed(code: int) -> bytes:
    # The token is echoed here to prove that IBKR's own words are never passed on.
    return (
        f"<FlexStatementResponse><Status>Fail</Status><ErrorCode>{code}</ErrorCode>"
        f"<ErrorMessage>Problem with {TOKEN}</ErrorMessage></FlexStatementResponse>"
    ).encode()


class Server:
    """Answers from a list, and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked: list[tuple[str, dict[str, str]]] = []
        self.slept: list[float] = []

    def get(self, url, params):
        self.asked.append((url, params))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def client(self) -> FlexClient:
        return FlexClient(lambda: TOKEN, get=self.get, sleep=self.slept.append)


def everything_said(error: BaseException) -> str:
    """All text an error could show anywhere, including variables in the app's own frames."""
    parts, seen = [], error
    while seen is not None:
        parts += [str(seen), repr(seen), repr(vars(seen))]
        parts += traceback.format_exception(seen)
        for frame in traceback.TracebackException.from_exception(seen, capture_locals=True).stack:
            if "/app/" in frame.filename:
                parts.append(repr(frame.locals))
        seen = seen.__cause__ or seen.__context__
    return "\n".join(parts)


def failure(server: Server) -> FlexError:
    with pytest.raises(FlexError) as caught:
        server.client().fetch("123456")
    return caught.value


# fetching


def test_fetch_asks_then_collects():
    server = Server(SENT, ACTIVITY)
    assert server.client().fetch("123456") == ACTIVITY
    base = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService/"
    assert server.asked == [
        (base + "SendRequest", {"t": TOKEN, "q": "123456", "v": "3"}),
        (base + "GetStatement", {"t": TOKEN, "q": "987", "v": "3"}),
    ]


def test_not_ready_is_retried_and_then_succeeds():
    server = Server(failed(1001), SENT, failed(1019), failed(1018), ACTIVITY)
    assert server.client().fetch("123456") == ACTIVITY
    assert len(server.asked) == 5


def test_requests_stay_within_ibkrs_limits():
    server = Server(SENT, *[failed(1019)] * 50)
    error = failure(server)
    assert "few minutes" in str(error)
    assert min(server.slept) >= 1
    clock, times = 0.0, []
    for wait in server.slept:
        clock += wait
        times.append(clock)
    assert all(sum(t <= x < t + 60 for x in times) <= 9 for t in times)
    assert clock < 300


@pytest.mark.parametrize("code", [1012, 1015, 1013, 1014, 1003, 1020, 1025, 4242])
def test_a_final_refusal_is_explained_once_without_the_token(code):
    server = Server(failed(code))
    error = failure(server)
    assert len(server.asked) == 1
    assert str(error).endswith(".") and "Problem with" not in str(error)
    assert TOKEN not in everything_said(error)


def test_an_expired_token_says_what_to_do():
    message = str(failure(Server(failed(1012))))
    assert "expired" in message and "app.secrets" in message


URL = f"https://ndcdyn.interactivebrokers.com/x?t={TOKEN}"


@pytest.mark.parametrize(
    "problem",
    [
        HTTPError(URL, 500, f"bad {TOKEN}", {}, None),
        URLError(f"no route for {URL}"),
        TimeoutError(URL),
        ValueError(URL),
        f"<html>login {TOKEN}</html>".encode(),
        f'"ClientAccountID","Symbol"\n{TOKEN}'.encode(),
        f"<FlexStatementResponse><Status>{TOKEN}".encode(),
        f"<FlexStatementResponse><Status>Success</Status><x>{TOKEN}</x></FlexStatementResponse>".encode(),
        b"",
    ],
    ids=lambda p: type(p).__name__,
)
@pytest.mark.parametrize("step", ["send", "collect"])
def test_no_failure_can_show_the_token(problem, step, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    error = failure(Server(problem) if step == "send" else Server(SENT, problem))
    assert str(error).endswith(".")
    assert TOKEN not in everything_said(error)
    assert TOKEN not in caplog.text + "".join(capsys.readouterr())


def test_a_spreadsheet_report_says_to_choose_xml():
    error = failure(Server(SENT, b'"ClientAccountID","Symbol"\n"U1000001","AAAA"'))
    assert "XML" in str(error)


def test_the_client_never_shows_the_token():
    assert TOKEN not in repr(FlexClient(lambda: TOKEN)) + str(FlexClient(lambda: TOKEN))


def test_no_saved_token_is_explained():
    with pytest.raises(FlexError, match="app.secrets"):
        FlexClient(lambda: "").fetch("123456")


def test_the_download_names_itself_plainly(monkeypatch):
    asked = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self):
            return b"ok"

    def open_(request, timeout):
        asked.append(request)
        return Reply()

    monkeypatch.setattr(flex, "_opener", SimpleNamespace(open=open_))
    assert flex._download("https://example.test/x", {"t": "1", "q": "a b"}) == b"ok"
    assert asked[0].full_url == "https://example.test/x?t=1&q=a+b"
    assert asked[0].get_header("User-agent") == "flex-client/1.0"


@pytest.mark.parametrize(
    ("target", "followed"),
    [
        ("https://gdcdyn.interactivebrokers.com/y", True),
        ("http://ndcdyn.interactivebrokers.com/y", False),
        ("https://interactivebrokers.com.example.test/y", False),
    ],
)
def test_the_token_is_only_ever_sent_on_to_ibkr(target, followed):
    request = flex.Request("https://ndcdyn.interactivebrokers.com/x")
    onward = flex._StayWithIBKR().redirect_request(request, None, 302, "", {}, target)
    assert (onward is not None) is followed


# reading


def test_parse_activity():
    first, second = flex.parse(ACTIVITY)
    assert (first.account, first.currency) == ("U1000001", "CAD")
    assert first.nav[0] == (date(2026, 2, 2), Decimal("5000.00"))
    assert [d.day for d, _ in first.nav] == [2, 3, 4, 5, 6]
    assert first.flows == [
        Flow(date(2026, 2, 4), Decimal("1600"), "deposit"),
        Flow(date(2026, 2, 4), Decimal("500.00"), "deposit"),
        Flow(date(2026, 2, 5), Decimal("-100"), "withdrawal"),
        Flow(date(2026, 2, 6), Decimal("50"), "transfer"),
    ]
    assert len(first.trades) == 6  # orders and closed lots repeat the same trades
    leg = first.trades[3]
    assert leg == FlexTrade(
        when=datetime(2026, 2, 3, 10, 15, 2, tzinfo=ZoneInfo("America/New_York")),
        symbol="BBBB  260320C00110000",
        underlying="BBBB",
        asset="OPT",
        quantity=Decimal(-1),
        price=Decimal("1.10"),
        order_id="502",
        code="O",
        con_id=202,
    )
    assert first.trades[5].quantity == -2  # a sale is negative even if the report left it positive
    assert first.trades[0].underlying == "AAAA"
    assert [t.con_id for t in first.trades] == [101, 101, 201, 202, 301, 302]
    assert first.realized == [(date(2026, 2, 6), Decimal("-1012.50"))]
    assert first.covers == second.covers == [(date(2026, 2, 2), date(2026, 2, 6))]
    assert (second.account, second.flows, second.trades) == ("U1000002", [], [])
    assert second.realized == []  # no such section


def test_parse_confirms():
    (account,) = flex.parse(CONFIRMS)
    assert account.nav == [] and account.flows == [] and account.realized == []
    assert {t.con_id for t in account.trades} == {0}  # this one doesn't say
    assert [(t.price, t.order_id, t.code) for t in account.trades] == [
        (Decimal("5.00"), "601", "C"),
        (Decimal("1.50"), "601", "C"),
    ]


def test_a_report_split_by_day_is_joined_back_together():
    """The setup guide turns on Breakout by Day, so each day is its own statement."""

    def day(*values):
        rows = "".join(
            f'<EquitySummaryByReportDateInBase reportDate="{d}" total="{v}"/>' for d, v in values
        )
        return (
            '<FlexStatement accountId="U1000001"><AccountInformation currency="CAD"/>'
            f"<EquitySummaryInBase>{rows}</EquitySummaryInBase></FlexStatement>"
        )

    xml = (
        '<FlexQueryResponse type="AF"><FlexStatements>'
        + day(("2026-02-02", 1))
        + day(("2026-02-02", 1), ("2026-02-03", 2))  # the day before can be repeated
        + '<FlexStatement accountId="U1000001"/>'  # a day with nothing to say
        + "</FlexStatements></FlexQueryResponse>"
    )
    (account,) = flex.parse(xml.encode())
    assert account.currency == "CAD"
    assert account.nav == [(date(2026, 2, 2), Decimal(1)), (date(2026, 2, 3), Decimal(2))]
    assert account.covers == []  # none of these statements says


def realized(*rows, on_row=True, on_statement=True):
    """What is read from one statement for each row, given as (from, to, amount)."""
    statements = ""
    for start, end, amount in rows:
        dates = f'fromDate="{start}" toDate="{end}"'
        statements += (
            f'<FlexStatement accountId="U1000001" {dates if on_statement else ""}>'
            '<AccountInformation currency="CAD"/><EquitySummaryInBase/>'
            f'<ChangeInNAV {dates if on_row else f"""toDate="{end}" """} realized="{amount}"/>'
            "</FlexStatement>"
        )
    xml = (
        f'<FlexQueryResponse type="AF"><FlexStatements>{statements}</FlexStatements>'
        "</FlexQueryResponse>"
    )
    return flex.parse(xml.encode())[0].realized


def test_realized_profit_is_one_figure_for_each_day():
    rows = [("20260203", "20260203", 5), ("20260202", "20260202", 1), ("20260202", "20260202", 1)]
    assert realized(*rows) == [(date(2026, 2, 2), 1), (date(2026, 2, 3), 5)]


def test_realized_profit_for_a_longer_time_cannot_be_added_up():
    """Without Breakout by Day, each morning's figure repeats most of the one before."""
    assert realized(("20260202", "20260202", 1), ("20260101", "20260203", 5)) == []


def test_a_row_without_its_first_day_has_its_statements():
    """Two reports a day apart would otherwise add up to twice the profit."""
    whole = [("20260101", "20260203", 100), ("20260102", "20260204", 105)]
    assert realized(*whole, on_row=False) == []
    assert realized(("20260203", "20260203", 5), on_row=False) == [(date(2026, 2, 3), 5)]
    with pytest.raises(FlexError, match="Change in NAV section has no From Date"):
        realized(*whole, on_row=False, on_statement=False)


def test_trade_date_and_time_can_be_separate_fields():
    split = CONFIRMS.replace(
        b'dateTime="20260206;101100"', b'tradeDate="20260206" tradeTime="101100"'
    )
    assert flex.parse(split) == flex.parse(CONFIRMS)


@pytest.mark.parametrize(
    ("find", "replace", "named"),
    [
        (b"EquitySummaryInBase", b"Something", "Net Asset Value"),
        (b"<AccountInformation", b"<Something", "Account Information"),
        (b' tradePrice="', b' other="', "Trade Price"),
        (b' fxRateToBase="', b' other="', "FX Rate to Base"),
        (b' positionAmountInBase="50" cashTransfer="0"', b"", "Position Amount in Base"),
        (b' positionAmountInBase="50"', b"", "Position Amount in Base"),
        (b'levelOfDetail="EXECUTION"', b'levelOfDetail="ORDER"', "Executions"),
        (b'dateTime="20260203;093001"', b'dateTime="03/02/26 9:30"', "yyyyMMdd"),
        (b'total="7100"', b'total="lots"', "Total"),
        (b' realized="-1,012.50"', b"", "Change in NAV section has no Realized"),
    ],
)
def test_what_is_missing_is_named(find, replace, named):
    assert find in ACTIVITY
    with pytest.raises(FlexError, match=named) as caught:
        flex.parse(ACTIVITY.replace(find, replace))
    assert "U1000001" not in str(caught.value)


def test_missing_confirms_section_is_named():
    with pytest.raises(FlexError, match="Trade Confirmation section"):
        flex.parse(CONFIRMS.replace(b"TradeConfirms", b"Something"))


def moved(rows: str) -> list[Flow]:
    """The flows from a report with these rows and nothing else of interest."""
    xml = (
        '<FlexQueryResponse type="AF"><FlexStatements><FlexStatement accountId="U1000001">'
        '<AccountInformation currency="CAD"/><EquitySummaryInBase/>'
        f"{rows}</FlexStatement></FlexStatements></FlexQueryResponse>"
    )
    return flex.parse(xml.encode())[0].flows


def cash(amount=1000, **fields) -> str:
    fields = {"type": "Deposits/Withdrawals", "fxRateToBase": 1, "reportDate": "20260204",
              "amount": amount} | fields
    return f"<CashTransaction {attributes(fields)}/>"


def transfer(**fields) -> str:
    fields = {"fxRateToBase": 1, "reportDate": "20260204", "direction": "IN"} | fields
    return f"<Transfer {attributes(fields)}/>"


def attributes(fields) -> str:
    return " ".join(f'{name}="{value}"' for name, value in fields.items())


DAY = date(2026, 2, 4)


def test_a_cash_section_with_only_totals_says_to_choose_detail():
    totals = cash(levelOfDetail="SUMMARY")
    with pytest.raises(FlexError, match="Detail for Cash Transactions"):
        moved(f"<CashTransactions>{totals}</CashTransactions>")
    both = f"<CashTransactions>{totals}{cash(levelOfDetail='DETAIL')}</CashTransactions>"
    assert moved(both) == [Flow(DAY, Decimal(1000), "deposit")]
    assert moved("<CashTransactions/>") == []  # nothing happened, which is not a mistake


@pytest.mark.parametrize(
    ("fields", "named"),
    [
        ({"assetCategory": "STK", "quantity": 10, "cashTransfer": 0}, "Position Amount in Base"),
        ({"assetCategory": "STK", "quantity": 10}, "Position Amount in Base"),
        ({"assetCategory": "STK", "cashTransfer": 0}, "Position Amount in Base"),
        ({"quantity": 10, "cashTransfer": 0}, "Position Amount in Base"),
        ({"assetCategory": "CASH", "quantity": 10, "cashTransfer": 0}, "Position Amount in Base"),
        ({"assetCategory": "CASH"}, "Cash Transfer"),
        ({"assetCategory": "CASH", "quantity": 0, "cashTransfer": ""}, "Cash Transfer"),
    ],
)
def test_a_transfer_with_no_amount_is_an_error_not_a_zero(fields, named):
    with pytest.raises(FlexError, match=named):
        moved(f"<Transfers>{transfer(**fields)}</Transfers>")


@pytest.mark.parametrize(
    ("fields", "amount"),
    [
        ({"assetCategory": "CASH", "cashTransfer": 100, "fxRateToBase": "1.25"}, 125),
        ({"assetCategory": "CASH", "cashTransfer": 100, "positionAmountInBase": 0}, 100),
        ({"assetCategory": "CASH", "cashTransfer": 100, "positionAmountInBase": 100}, 100),
        ({"assetCategory": "CASH", "positionAmountInBase": 100}, 100),  # no Cash Transfer field
        ({"assetCategory": "CASH", "cashTransfer": 100, "direction": "OUT"}, -100),
        ({"assetCategory": "CASH", "cashTransfer": -100, "direction": "OUT"}, -100),
        ({"assetCategory": "STK", "quantity": 5, "positionAmountInBase": 50}, 50),
        ({"assetCategory": "STK", "quantity": -5, "positionAmountInBase": -50}, -50),  # a short
    ],
)
def test_what_a_transfer_adds(fields, amount):
    assert moved(f"<Transfers>{transfer(**fields)}</Transfers>") == [
        Flow(DAY, Decimal(amount), "transfer")
    ]


def test_a_transfer_the_size_of_a_deposit_is_still_counted():
    """Being equal on the same day doesn't make them one. The probe points it out instead."""
    in_cash = transfer(assetCategory="CASH", cashTransfer=1000)
    flows = moved(
        f"<CashTransactions>{cash()}</CashTransactions><Transfers>{in_cash}{in_cash}</Transfers>"
    )
    assert [(f.amount_base, f.kind) for f in flows] == [
        (1000, "deposit"), (1000, "transfer"), (1000, "transfer"),
    ]


def test_one_movement_listed_in_both_sections_is_counted_once():
    """The same transaction number is proof."""
    flows = moved(
        f"<CashTransactions>{cash(transactionID=77)}</CashTransactions><Transfers>"
        f"{transfer(assetCategory='CASH', cashTransfer=1000, transactionID=77)}"
        f"{transfer(assetCategory='CASH', cashTransfer=1000, transactionID=78)}</Transfers>"
    )
    assert [f.kind for f in flows] == ["deposit", "transfer"]


@pytest.mark.parametrize("quantity", [10, -10])
@pytest.mark.parametrize("amount", [500, -500])
def test_a_position_moved_out_is_marked_because_it_could_be_a_short(quantity, amount):
    """Losing a short adds value. IBKR doesn't say if it puts a minus on what goes out, so the
    signs can't tell a short from an ordinary holding."""
    out = transfer(
        assetCategory="STK", direction="OUT", quantity=quantity, positionAmountInBase=amount
    )
    assert moved(f"<Transfers>{out}</Transfers>") == [Flow(DAY, Decimal(-500), "position out")]


# using


def account(nav, flows=()):
    return FlexAccount(
        "U1000001",
        "CAD",
        [(date(2026, 2, d), Decimal(v)) for d, v in nav],
        [Flow(date(2026, 2, d), Decimal(a), "deposit") for d, a in flows],
        [],
    )


def test_a_deposit_day_is_a_jump_explained_by_its_flow():
    (jump,) = flex.nav_jumps(flex.parse(ACTIVITY)[0])
    assert jump == (date(2026, 2, 4), Decimal(2050), Decimal(2100))


def test_a_jump_with_no_deposit_has_no_flow():
    assert flex.nav_jumps(account([(2, 100), (3, 130)])) == [(date(2026, 2, 3), 30, 0)]


def test_a_weekend_deposit_counts_towards_monday():
    a = account([(6, 100), (9, 200)], flows=[(7, 100)])
    assert flex.nav_jumps(a) == [(date(2026, 2, 9), 100, 100)]


def test_a_first_deposit_into_an_empty_account_is_a_jump():
    a = account([(2, 0), (3, 0), (4, 500)], flows=[(4, 500)])
    assert flex.nav_jumps(a) == [(date(2026, 2, 4), 500, 500)]


def test_jumps_at_the_threshold_and_down_count():
    assert len(flex.nav_jumps(account([(2, 100), (3, 85)]))) == 1
    assert flex.nav_jumps(account([(2, 100), (3, 86)])) == []


def test_spreads_are_found_by_order_or_else_by_minute():
    by_order, by_minute = flex.spread_groups(flex.parse(ACTIVITY)[0].trades)
    assert {t.order_id for t in by_order} == {"502"} and len(by_order) == 2
    assert [t.order_id for t in by_minute] == ["503", "504"]


def trade(symbol, underlying, minute, order_id="", second=0, hour=10, code=""):
    when = datetime(2026, 2, 3, hour, minute, second, tzinfo=UTC)
    return FlexTrade(when, symbol, underlying, "OPT", Decimal(1), Decimal(1), order_id, code)


def test_trades_that_are_not_spreads_are_left_out():
    trades = [
        trade("X1", "X", 1),  # no order id: must not be lumped with the other blanks
        trade("Y1", "Y", 2),
        trade("Z1", "Z", 3, "9"),  # two part-fills of one contract
        trade("Z1", "Z", 3, "9", second=5),
        trade("W1", "W", 0, hour=0),  # midnight means the report gave no time
        trade("W2", "W", 0, hour=0),
    ]
    assert flex.spread_groups(trades) == []


@pytest.mark.parametrize("code", ["Ep", "A", "Ex", "C;Ep", "A; O", "AEx", "MEx", "GEA"])
def test_an_expiry_or_assignment_is_not_a_spread(code):
    ended = [trade("X1", "X", 20, code=code), trade("X2", "X", 20, code=code)]
    assert flex.spread_groups(ended) == []
    # A real spread in the same minute is still found, without them.
    spread = [trade("X3", "X", 20, code="O;P"), trade("X4", "X", 20, code="C")]
    assert flex.spread_groups([*ended, *spread]) == [spread]


@pytest.mark.parametrize("blank", [b"0", b"-", b"--", b" ", b""])
def test_a_placeholder_order_number_is_no_order_number(blank):
    xml = ACTIVITY
    for order_id in (b"501", b"502", b"503", b"504"):
        xml = xml.replace(b'ibOrderID="' + order_id + b'"', b'ibOrderID="' + blank + b'"')
    trades = flex.parse(xml)[0].trades
    assert {t.order_id for t in trades} == {""}
    assert [{t.underlying for t in g} for g in flex.spread_groups(trades)] == [{"BBBB"}, {"CCCC"}]


def test_trades_sharing_only_a_placeholder_order_number_are_not_a_spread():
    assert flex.spread_groups([trade("X1", "X", 1, "0"), trade("Y1", "Y", 2, "0")]) == []


# the Keychain


@pytest.fixture
def keychain(monkeypatch):
    saved: dict[tuple[str, str], str] = {}
    monkeypatch.setattr(secrets.keyring, "get_password", lambda s, n: saved.get((s, n)))
    monkeypatch.setattr(secrets.keyring, "set_password", lambda s, n, v: saved.update({(s, n): v}))
    return saved


def test_saving_asks_for_the_token_out_of_sight(keychain, capsys):
    shown, hidden = iter(["not a number", "123456", ""]), iter([f" {TOKEN} "])
    prompts = []

    def ask_hidden(prompt):
        prompts.append(prompt)
        return next(hidden)

    assert secrets.main(ask=lambda _: next(shown), ask_hidden=ask_hidden) == 0
    assert keychain == {
        ("portfolio-terminal", secrets.FLEX_TOKEN): TOKEN,
        ("portfolio-terminal", secrets.ACTIVITY_QUERY): "123456",
    }
    assert len(prompts) == 1 and "token" in prompts[0].lower()
    assert TOKEN not in "".join(capsys.readouterr())


def test_a_locked_keychain_is_explained(monkeypatch):
    def locked(*_):
        raise secrets.keyring.errors.KeyringLocked("details")

    monkeypatch.setattr(secrets.keyring, "get_password", locked)
    with pytest.raises(secrets.KeychainError, match="Keychain"):
        secrets.read(secrets.FLEX_TOKEN)
