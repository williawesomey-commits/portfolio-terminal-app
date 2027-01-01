"""Two invented accounts added up into one, checked against sums done by hand."""

import json
from dataclasses import replace
from datetime import date

import pytest

from app.engine.book import apart, build, named_trades, settled
from tests import invented
from tests.invented import TODAY, holding, holding_only, option, shares


def test_the_whole_book_adds_up():
    a = build(invented.ACCOUNTS, TODAY).account
    assert a["value"] == pytest.approx(20_827)
    figures = (a["cash"], a["accrued"], a["day"], a["gain"], a["keep"], a["spare"], a["power"])
    assert figures == pytest.approx((4_700, 7, 188, 1_520, 8_896, 2_224, 6_700))
    assert a["cushion"] == pytest.approx(20.0)  # the margin account's; the TFSA would give 17.5
    assert a["doubts"] == []


def test_the_keys_are_the_screens():
    book = build(invented.ACCOUNTS, TODAY)
    always = (
        "value cash accrued day gain realised realisedTo keep spare power exposure uncounted "
        "exposures cushion marginRule doubts normal marginOnly"
    )
    assert set(book.account) == set(always.split())
    assert book.account["marginOnly"] is True
    assert (book.account["normal"], book.account["realised"], book.account["realisedTo"]) == (
        None,
        None,
        None,
    )
    assert book.account["marginRule"] == (
        "In Canadian dollars. Margin as TWS works it out, for the margin account only"
    )
    position = "id name symbol side legs value day gain exposure trades test thesis state"
    leg = "name detail price cost value day dayPercent gain exposure option"
    for p in book.positions:
        assert set(p) == set(position.split())
        assert all(set(each) == set(leg.split()) for each in p["legs"])
        assert (p["trades"], p["test"], p["thesis"]) == ([], None, None)
        assert p["state"] == {"text": "No thesis", "level": "none"}
    json.dumps([book.account, book.positions], allow_nan=False)
    assert "U1234567" not in json.dumps([book.account, book.positions])


def test_an_account_type_we_do_not_know_leaves_the_margin_figures_missing():
    a = build(invented.with_kind("U7654321", None), TODAY).account
    assert (a["cushion"], a["keep"], a["spare"], a["power"]) == (None, None, None, None)
    assert a["value"] == pytest.approx(20_827)


def test_without_exactly_one_margin_account_the_margin_figures_are_missing():
    margin, tfsa = invented.ACCOUNTS
    for accounts in ((tfsa,), (margin, replace(margin, account="U1111111"))):
        a = build([replace(each, selling=True) for each in accounts], TODAY).account
        assert (a["cushion"], a["keep"], a["spare"], a["power"]) == (None, None, None, None)
        assert "selling" not in a


def test_only_the_margin_account_can_be_sold_out():
    margin, tfsa = invented.ACCOUNTS
    assert "selling" not in build(invented.ACCOUNTS, TODAY).account
    assert "selling" not in build([margin, replace(tfsa, selling=True)], TODAY).account
    assert build([replace(margin, selling=True), tfsa], TODAY).account["selling"] is True


def test_one_account_alone():
    a = build([invented.MARGIN], TODAY).account
    assert "marginOnly" not in a
    assert (a["value"], a["cushion"]) == pytest.approx((11_120, 20.0))


def test_a_cushion_needs_a_value_above_zero():
    a = build([replace(invented.MARGIN, net=-100, spare=-200)], TODAY).account
    assert (a["spare"], a["cushion"], a["exposure"]) == (-200, None, None)


def test_exposure_by_hand():
    book = build(invented.ACCOUNTS, TODAY)
    known = {p["id"]: p["exposure"] for p in book.positions}
    assert known["qld-margin"] == pytest.approx(14_000)  # 100 x 50 x 2 x 1.40
    assert known["qqq-margin-270319c500"] is None  # the call has no delta yet
    assert known["xiu.to-tfsa"] == pytest.approx(8_000)
    assert known["pton-margin"] == pytest.approx(-560)
    assert book.account["uncounted"] == ["QQQ Mar 19 500 call"]
    assert book.account["exposure"] == pytest.approx(21_440 / 20_827)


def test_the_largest_exposure_comes_first_and_the_unknown_last():
    book = build(invented.ACCOUNTS, TODAY)
    assert [p["name"] for p in book.positions] == [
        "QLD",
        "XIU",
        "Peloton Interactive",
        "QQQ Mar 19 500 call",
    ]
    assert [(e["symbol"], e["name"], e["idea"]) for e in book.account["exposures"]] == [
        ("QQQ", "Nasdaq-100", "qld-margin"),
        ("XIU.TO", "XIU", "xiu.to-tfsa"),
        ("PTON", "Peloton Interactive", "pton-margin"),
    ]


def test_an_option_counts_by_its_delta():
    book = build(invented.with_greeks(delta=0.55, under=480), TODAY)
    call = next(leg for p in book.positions for leg in p["legs"] if "call" in leg["name"])
    assert call["exposure"] == pytest.approx(36_960)  # 1 x 100 x 480 x 0.55 x 1.40
    assert call["option"] == {"days": 82, "delta": 0.55, "decay": None}


@pytest.mark.parametrize("greeks", [{"delta": 0.55}, {"under": 480}])
def test_an_option_needs_both_its_delta_and_what_it_follows(greeks):
    book = build(invented.with_holding(3, **greeks), TODAY)
    assert book.account["uncounted"] == ["QQQ Mar 19 500 call"]


def test_a_delta_of_zero_is_a_figure():
    book = build(invented.with_greeks(delta=0.0, under=480), TODAY)
    assert book.account["uncounted"] == []


def test_a_row_for_each_trade_and_one_exposure_for_what_they_follow():
    book = build(invented.with_greeks(delta=0.55, under=480), TODAY)
    rows = {p["id"]: p for p in book.positions}
    assert [leg["detail"] for leg in rows["qld-margin"]["legs"]] == ["100 shares, 2x fund"]
    assert [leg["detail"] for leg in rows["qqq-margin-270319c500"]["legs"]] == ["1 contract"]
    top = book.account["exposures"][0]
    assert (top["name"], top["symbol"], top["idea"]) == (
        "Nasdaq-100",
        "QQQ",
        "qqq-margin-270319c500",
    )
    assert top["exposure"] == pytest.approx(50_960)  # 14,000 of QLD and 36,960 of the call


def test_shares_and_the_call_sold_on_them_are_one_trade():
    [p] = build(invented.nvdl(shares=(100, 0), calls=1), TODAY).positions
    assert (p["id"], p["name"], len(p["legs"])) == ("nvdl-margin", "NVDL covered call", 2)
    assert p["exposure"] == pytest.approx(13_440)  # (100 - 100 x 0.40) x 80 x 2 x 1.40


def test_a_tfsa_never_covers_a_call_in_the_margin_account():
    book = build(invented.nvdl(shares=(0, 100), calls=1), TODAY)
    assert {p["id"]: p["name"] for p in book.positions} == {
        "nvdl-tfsa": "NVDL, TFSA",
        "nvdl-margin-270319c90": "NVDL Mar 19 90 call",
    }
    [only] = book.account["exposures"]
    assert (only["name"], only["exposure"]) == ("Nvidia", pytest.approx(13_440))


def test_too_few_shares_are_not_a_covered_call():
    book = build(invented.nvdl(shares=(50, 0), calls=1), TODAY)
    assert {p["name"] for p in book.positions} == {"NVDL", "NVDL Mar 19 90 call"}


def test_a_covered_call_without_a_delta_names_the_call_it_leaves_out():
    margin, tfsa = invented.nvdl(shares=(100, 0), calls=1)
    held = tuple(replace(h, delta=None) for h in margin.holdings)
    book = build([replace(margin, holdings=held), tfsa], TODAY)
    [p] = book.positions
    assert p["exposure"] == pytest.approx(22_400)  # the shares alone
    assert book.account["uncounted"] == ["NVDL Mar 19 90 call"]


def test_a_spread_is_one_row_with_its_legs_beneath():
    [p] = build(
        invented.puts((500, -1, 6, "10:02"), (495, 1, 4.5, "10:02")), TODAY
    ).positions
    assert (p["id"], p["name"], len(p["legs"])) == (
        "spy-margin-270319p495",
        "SPY bull put spread",
        2,
    )
    assert p["value"] == pytest.approx(-210)  # (4.50 - 6.00) x 100 x 1.40
    assert [(leg["name"], leg["detail"]) for leg in p["legs"]] == [
        ("SPY Mar 19 500 put", "1 contract sold"),
        ("SPY Mar 19 495 put", "1 contract"),
    ]


def test_two_spreads_on_one_ticker_are_two_rows():
    book = build(
        invented.puts(
            (500, -1, 6, "10:02"),
            (495, 1, 4.5, "10:02"),
            (480, -1, 3, "11:30"),
            (475, 1, 2, "11:30"),
        ),
        TODAY,
    )
    assert {p["name"] for p in book.positions} == {
        "SPY bull put spread 500/495",
        "SPY bull put spread 480/475",
    }


def test_without_a_record_legs_are_paired_only_when_there_is_one_way():
    one = build(invented.puts((500, -1, 6, None), (495, 1, 4.5, None)), TODAY)
    assert [p["name"] for p in one.positions] == ["SPY bull put spread"]
    several = build(
        invented.puts(
            (500, -1, 6, None), (495, 1, 4.5, None), (480, -1, 3, None), (475, 1, 2, None)
        ),
        TODAY,
    )
    assert len(several.positions) == 4


def spread(first_id, expiry=invented.MARCH):
    return [
        option(first_id, "SPY", "P", 500, -1, expiry=expiry),
        option(first_id + 1, "SPY", "P", 495, 1, expiry=expiry),
    ]


def names(accounts):
    return sorted(p["name"] for p in build(accounts, TODAY).positions)


def test_names_that_clash_add_strikes_then_expiry_then_the_account():
    june = date(2027, 6, 18)
    assert names(holding_only(spread(1) + spread(3, june))) == [
        "SPY bull put spread 500/495 Jun 18",
        "SPY bull put spread 500/495 Mar 19",
    ]
    assert names(holding_only(spread(1), spread(1))) == [
        "SPY bull put spread 500/495 Mar 19",
        "SPY bull put spread 500/495 Mar 19, TFSA",
    ]
    call = option(1, "QQQ", "C", 500, 1)
    assert names(holding_only([call], [call])) == [
        "QQQ Mar 19 500 call",
        "QQQ Mar 19 500 call, TFSA",
    ]


def test_a_strike_in_the_thousands_is_written_one_way():
    held = [option(k, "SPX", "P", s, q) for k, s, q in ((1, 5000, -1), (2, 4995, 1))]
    trades = named_trades(holding_only(held, held))
    assert (trades[0].id, trades[0].name) == (
        "spx-margin-270319p4995",
        "SPX bull put spread 5000/4995 Mar 19",
    )


def test_the_same_shares_in_two_accounts_are_two_rows():
    xiu = invented.TFSA.holdings[0]
    book = build(holding_only([xiu], [xiu]), TODAY)
    assert {p["id"]: p["name"] for p in book.positions} == {
        "xiu.to-margin": "XIU",
        "xiu.to-tfsa": "XIU, TFSA",
    }
    [only] = book.account["exposures"]
    assert (only["name"], only["exposure"]) == ("XIU", pytest.approx(16_000))


def future(con_id, symbol, expiry, **more):
    return holding(con_id, symbol, 2, 60, "FUT", multiplier=100, expiry=expiry, **more)


def test_a_future_has_exposure_but_no_value():
    mcl = future(1, "MCL.F", date(2027, 1, 19), value=12_000, day=50, gain=30)
    book = build(holding_only([mcl]), TODAY)
    [p] = book.positions
    assert (p["id"], p["name"], p["value"]) == ("mcl.f-margin", "Crude oil", 0)
    assert (p["exposure"], p["day"], p["gain"]) == pytest.approx((16_800, 70, 42))
    [leg] = p["legs"]
    assert (leg["name"], leg["detail"], leg["dayPercent"]) == ("MCL Jan 19", "2 futures", None)
    assert book.account["doubts"] == []


def test_a_future_whose_name_sounds_like_leverage_is_still_counted():
    bond = future(1, "UB.F", invented.MARCH, long_name="ULTRA BOND")
    assert build(holding_only([bond]), TODAY).account["uncounted"] == []


def test_two_months_of_one_future_are_told_apart():
    held = [future(1, "MCL.F", date(2027, 1, 19)), future(2, "MCL.F", date(2027, 2, 19))]
    book = build(holding_only(held), TODAY)
    assert {p["id"]: p["name"] for p in book.positions} == {
        "mcl.f-margin-270119": "Crude oil Jan 19",
        "mcl.f-margin-270219": "Crude oil Feb 19",
    }


def test_two_companies_that_shorten_to_one_name_add_their_tickers():
    held = [
        shares(1, "AAA", 1, 10, "EXAMPLE INC", "COMMON"),
        shares(2, "BBB", 1, 10, "EXAMPLE CORP", "COMMON"),
    ]
    assert names(holding_only(held)) == ["Example, AAA", "Example, BBB"]


def test_two_accounts_of_one_kind_still_have_an_id_and_a_name_for_each_row():
    margin = invented.MARGIN
    trades = named_trades([margin, replace(margin, account="U1111111")])
    assert len(trades) == len({t.id for t in trades}) == len({t.name for t in trades}) == 6


def test_every_trade_knows_its_account_and_its_legs():
    trades = named_trades(invented.nvdl(shares=(0, 100), calls=1))
    assert [(t.id, t.account.kind, [h.con_id for h in t.legs]) for t in trades] == [
        ("nvdl-margin-270319c90", "margin", [11]),
        ("nvdl-tfsa", "TFSA", [10]),
    ]


def test_legs_without_a_plain_name_are_counted():
    held = [option(k, "SPY", "C", 500 + k, 1) for k in (1, 2, 3)]
    opened = [invented.Opening(k, invented.at("10:02"), 1) for k in (1, 2, 3)]
    [p] = build(holding_only(held, openings=opened), TODAY).positions
    assert (p["id"], p["name"]) == ("spy-margin-270319c501", "SPY, 3 legs")


def test_a_total_that_does_not_add_up_says_so():
    book = build(invented.with_net("U7654321", 9_807), TODAY)  # C$100 out
    assert book.account["doubts"] == ["value"]


@pytest.mark.parametrize("net, doubts", [(9_726, []), (9_728, ["value"]), (9_686, ["value"])])
def test_a_small_account_may_be_twenty_dollars_out(net, doubts):
    assert build(invented.with_net("U7654321", net), TODAY).account["doubts"] == doubts


@pytest.mark.parametrize("out, doubts", [(190, []), (210, ["value"])])
def test_a_large_account_may_be_a_five_hundredth_out(out, doubts):
    margin = replace(invented.MARGIN, cash=91_880 - out, net=100_000)
    assert build([margin], TODAY).account["doubts"] == doubts


def test_two_accounts_wrong_in_opposite_ways_do_not_cancel_out():
    margin, tfsa = invented.ACCOUNTS
    book = build([replace(margin, net=11_220), replace(tfsa, net=9_607)], TODAY)
    assert book.account["value"] == pytest.approx(20_827)
    assert book.account["doubts"] == ["value"]


def test_a_day_that_does_not_add_up_keeps_tws_figure_and_says_so():
    book = build(invented.with_day("U7654321", 95), TODAY)
    assert book.account["day"] == pytest.approx(263)
    assert book.account["doubts"] == ["day"]


def test_a_day_is_not_judged_once_a_holding_was_closed_in_it():
    sold = invented.changed("U1234567", day=168 + 140, closed_today=True)
    account = build(sold, TODAY).account
    assert (account["day"], account["doubts"]) == (pytest.approx(328), [])
    # Its value still is, and so is the other account's day.
    margin, tfsa = invented.changed("U1234567", net=12_000, closed_today=True)
    book = build([margin, replace(tfsa, day=95)], TODAY)
    assert book.account["doubts"] == ["value", "day"]


# QLD's 100 shares were bought today at US$51.98 with a fee of US$2, and closed at US$49. In the
# evening TWS counts the row from that close, up US$100. The account's day still has the US$300 lost
# before it: C$168 less C$420.
BOUGHT = {"traded_today": True, "quantity_today": 100, "paid_today": 5_200}


def after_the_close(day=168 - 420, **change):
    margin, tfsa = invented.with_holding(1, **BOUGHT | change)
    return settled(replace(margin, day=day)), tfsa


def test_in_the_evening_a_row_gets_back_what_todays_trade_made_before_the_close():
    p, account = row(after_the_close(), "QLD")
    assert p["day"] == p["legs"][0]["day"] == pytest.approx(140 - 420)
    assert (account["day"], account["doubts"]) == (pytest.approx(168 - 420 + 20), [])
    assert p["legs"][0]["dayPercent"] is None
    [(_, alone), _] = apart(after_the_close(), TODAY)
    assert (alone.account["doubts"], alone.positions[0]["day"]) == ([], pytest.approx(-280))


def test_shares_sold_from_a_holding_today_come_back_too():
    # 20 sold at US$39, so US$200 was lost on them before the close at US$49
    sold = after_the_close(168 - 280, quantity_today=-20, paid_today=-780)
    p, account = row(sold, "QLD")
    assert (p["day"], account["doubts"]) == (pytest.approx(140 - 280), [])


def test_while_the_rows_add_up_a_trade_changes_nothing():
    p, account = row(after_the_close(168), "QLD")
    assert (p["day"], account["doubts"]) == (pytest.approx(140), [])


@pytest.mark.parametrize(
    "change", [{}, {"paid_today": None}, {"live_value": None}, {"kind": "FUT"}]
)
def test_a_trade_that_does_not_explain_the_gap_leaves_the_doubt(change):
    day = 168 - 420 if change else 168 - 900
    p, account = row(after_the_close(day, **change), "QLD")
    assert (p["day"], account["doubts"][-1:]) == (pytest.approx(140), ["day"])


def test_a_short_that_lost_money_shows_its_price_rising():
    positions = build(invented.ACCOUNTS, TODAY).positions
    pton = next(p for p in positions if p["id"] == "pton-margin")
    assert pton["side"] == "Short"
    assert pton["legs"][0]["detail"] == "50 shares short"
    # 7.80 to 8.00, and C$14 lost
    assert pton["legs"][0]["dayPercent"] == pytest.approx(2.564, abs=0.001)
    assert pton["day"] == pytest.approx(-14)


def row(accounts, name):
    book = build(accounts, TODAY)
    return next(p for p in book.positions if p["name"] == name), book.account


def test_a_missing_day_is_missing_in_its_row_and_raises_no_doubt():
    p, account = row(invented.with_holding(1, day=None), "QLD")
    assert (p["day"], p["legs"][0]["day"], p["legs"][0]["dayPercent"]) == (None, None, None)
    assert account["day"] == pytest.approx(188)  # TWS's own
    assert account["doubts"] == []


def test_one_leg_without_a_day_leaves_its_whole_row_without_one():
    margin, tfsa = invented.nvdl(shares=(100, 0), calls=1)
    held = (margin.holdings[0], replace(margin.holdings[1], day=None, value=None, gain=None))
    [p] = build([replace(margin, holdings=held), tfsa], TODAY).positions
    assert (p["day"], p["value"], p["gain"]) == (None, None, None)


def test_a_missing_price_is_missing_and_named():
    gone = {"price": None, "value": None, "gain": None}
    p, account = row(invented.with_holding(1, **gone), "QLD")
    assert (p["value"], p["gain"], p["exposure"], p["side"]) == (None, None, None, "Long")
    assert account["uncounted"] == ["QQQ Mar 19 500 call", "QLD"]
    assert (account["gain"], account["doubts"]) == (None, ["value"])
    short, _ = row(invented.with_holding(2, **gone), "Peloton Interactive")
    assert short["side"] == "Short"


def test_a_currency_without_a_rate_is_missing_not_one_for_one():
    margin = replace(invented.MARGIN, rates={"CAD": 1.0})
    book = build([margin, invented.TFSA], TODAY)
    p = next(p for p in book.positions if p["name"] == "QLD")
    assert (p["value"], p["day"], p["gain"], p["exposure"]) == (None, None, None, None)
    assert (p["legs"][0]["price"], p["legs"][0]["dayPercent"]) == (50, pytest.approx(100 / 49))
    assert book.account["doubts"] == ["value"]


def test_a_missing_day_for_one_account_leaves_no_day_for_both():
    account = build(invented.with_day("U7654321", None), TODAY).account
    assert (account["day"], account["doubts"]) == (None, [])


@pytest.mark.parametrize(
    "change", [{"traded_today": True}, {"live_value": None}, {"live_value": 100}]
)
def test_no_percentage_without_a_whole_day_behind_it(change):
    p, _ = row(invented.with_holding(1, **change), "QLD")
    assert (p["legs"][0]["day"], p["legs"][0]["dayPercent"]) == (pytest.approx(140), None)


def test_a_fund_of_unknown_leverage_is_named_and_not_counted():
    held = [
        shares(1, "ZZZZ", 10, 20, "EXAMPLE DAILY BULL 2X"),
        option(2, "ZZZZ", "C", 25, 1, delta=0.5, under=20, long_name="EXAMPLE DAILY BULL 2X"),
        shares(3, "AAPL", 1, 10, "APPLE INC", "COMMON"),
    ]
    book = build(holding_only(held), TODAY)
    assert sorted(book.account["uncounted"]) == ["ZZZZ", "ZZZZ Mar 19 25 call"]
    assert book.account["exposure"] == pytest.approx(14 / book.account["value"])
    detail = next(p for p in book.positions if p["name"] == "ZZZZ")["legs"][0]["detail"]
    assert detail == "10 shares, unknown leverage"


def test_shares_count_when_only_the_option_on_them_sounds_leveraged():
    name = "ULTRA EXAMPLE HOLDINGS INC"  # TWS doesn't say that the option is on a company
    held = [
        option(1, "ZZZZ", "C", 25, -1, delta=0.5, under=20, long_name=name),
        shares(2, "ZZZZ", 100, 20, name, "COMMON"),
    ]
    book = build(holding_only(held), TODAY)
    [only] = book.account["exposures"]
    assert (only["symbol"], only["name"], only["exposure"]) == (
        "ZZZZ",
        "Ultra Example Holdings",
        pytest.approx(2_800),
    )
    assert book.account["uncounted"] == ["ZZZZ Mar 19 25 call"]


def test_nothing_known_is_missing_and_nothing_held_is_zero():
    only_call = replace(invented.MARGIN, holdings=invented.MARGIN.holdings[2:])
    assert build([only_call], TODAY).account["exposure"] is None
    empty = build([replace(invented.MARGIN, holdings=(), net=3_000, day=0)], TODAY)
    assert (empty.positions, empty.account["exposure"], empty.account["doubts"]) == ([], 0, [])


def test_an_inverse_fund_is_short_what_it_follows():
    [p] = build(holding_only([shares(1, "SQQQ", 10, 20)]), TODAY).positions
    assert (p["side"], p["exposure"], p["value"]) == ("Short", pytest.approx(-840), 280)
    assert p["legs"][0]["detail"] == "10 shares, -3x fund"


# Each account by itself


def test_each_account_has_a_book_of_its_own_with_the_margin_account_first():
    margin, tfsa = invented.ACCOUNTS
    found = apart([tfsa, margin], TODAY)
    assert [a.kind for a, _ in found] == ["margin", "TFSA"]
    whole = build(invented.ACCOUNTS, TODAY)
    for figure in ("value", "cash", "accrued", "day", "gain"):
        parts = sum(book.account[figure] for _, book in found)
        assert parts == pytest.approx(whole.account[figure]), figure
    ids = [{p["id"] for p in book.positions} for _, book in found]
    assert ids[0].isdisjoint(ids[1])
    assert ids[0] | ids[1] == {p["id"] for p in whole.positions}


def test_only_the_margin_account_has_margin_figures_of_its_own():
    [(_, margin), (_, tfsa)] = apart(invented.ACCOUNTS, TODAY)
    figures = ("keep", "spare", "power", "cushion")
    assert [margin.account[f] for f in figures] == [8_896, 2_224, 6_700, pytest.approx(20.0)]
    assert [tfsa.account[f] for f in figures] == [None] * 4
    assert "marginOnly" not in margin.account | tfsa.account
    assert margin.account["marginRule"] == "In Canadian dollars. Margin as TWS works it out"
    assert tfsa.account["marginRule"] == (
        "In Canadian dollars. A TFSA can't borrow, so it has no margin figures"
    )


def test_an_accounts_exposure_is_over_its_own_value():
    [_, (tfsa, book)] = apart(invented.ACCOUNTS, TODAY)
    assert book.account["exposure"] == pytest.approx(8_000 / tfsa.net)
    assert [e["idea"] for e in book.account["exposures"]] == ["xiu.to-tfsa"]


def test_a_doubt_is_only_about_its_own_account():
    [(_, margin), (_, tfsa)] = apart(invented.with_day("U7654321", 95), TODAY)
    assert (margin.account["doubts"], tfsa.account["doubts"]) == ([], ["day"])


def test_the_same_shares_in_both_keep_their_ids_and_need_no_account_in_their_names():
    accounts = holding_only([shares(1, "XIU.TO", 10, 40)], [shares(1, "XIU.TO", 20, 40)])
    whole = {p["id"]: p["name"] for p in build(accounts, TODAY).positions}
    own = [{p["id"]: p["name"] for p in book.positions} for _, book in apart(accounts, TODAY)]
    assert whole["xiu.to-tfsa"].endswith(", TFSA")
    assert set(whole) == set(own[0]) | set(own[1])
    assert own[1]["xiu.to-tfsa"] == own[0]["xiu.to-margin"]


@pytest.mark.parametrize(
    "accounts",
    [
        [invented.MARGIN],
        invented.with_kind("U7654321", None),
        invented.with_kind("U7654321", "margin"),
    ],
)
def test_accounts_that_no_name_tells_apart_are_only_shown_together(accounts):
    assert apart(accounts, TODAY) == []
