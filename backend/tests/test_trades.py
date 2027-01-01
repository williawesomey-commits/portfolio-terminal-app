"""Which legs are one trade, and what it is called."""

import random
from datetime import date

import pytest

from app.engine.trades import Opening, leg_name, link, strategy
from tests.invented import MARCH, at, holding, option, shares

JUNE = date(2027, 6, 18)


def legs(*wanted):
    """SPY legs: a number is shares, and (right, strike, quantity[, expiry]) an option."""
    return [
        shares(k, "SPY", w, 500) if isinstance(w, int) else option(k, "SPY", *w[:3], 5, *w[3:])
        for k, w in enumerate(wanted, 1)
    ]


def groups(holdings, openings=()):
    return {frozenset(h.con_id for h in trade) for trade in link(holdings, openings)}


def sets(*wanted):
    return {frozenset(w) for w in wanted}


@pytest.mark.parametrize(
    "wanted, name",
    [
        ([100, ("C", 520, -1)], "covered call"),
        ([250, ("C", 520, -1), ("C", 530, -1)], "covered call"),
        ([100, ("P", 480, 1)], "protective put"),
        ([100, ("P", 480, 1), ("C", 520, -1)], "collar"),
        ([("P", 500, -1), ("P", 495, 1)], "bull put spread"),
        ([("P", 500, 1), ("P", 495, -1)], "bear put spread"),
        ([("C", 500, 1), ("C", 505, -1)], "bull call spread"),
        ([("C", 500, -1), ("C", 505, 1)], "bear call spread"),
        ([("P", 480, 1), ("P", 485, -1), ("C", 515, -1), ("C", 520, 1)], "iron condor"),
        ([("C", 500, 1), ("P", 500, 1)], "straddle"),
        ([("C", 500, -1), ("P", 500, -1)], "straddle"),
        ([("C", 520, 1), ("P", 480, 1)], "strangle"),
        ([("C", 500, -1), ("C", 500, 1, JUNE)], "calendar spread"),
        ([("P", 500, 2), ("P", 500, -2, JUNE)], "calendar spread"),
    ],
)
def test_strategies(wanted, name):
    held = legs(*wanted)
    assert strategy(held) == name
    assert strategy(held[::-1]) == name


@pytest.mark.parametrize(
    "wanted",
    [
        [100],
        [("C", 500, 1)],
        [50, ("C", 520, -1)],  # not covered
        [100, ("C", 520, -1), ("C", 530, -1)],  # one of the two is not covered
        [100, ("P", 480, 2)],  # more puts than shares
        [100, ("C", 520, 1)],
        [-100, ("C", 520, -1)],
        [-100, ("P", 480, 1)],
        [("P", 500, -2), ("P", 495, 1)],  # a ratio
        [("P", 500, -1), ("P", 495, 1, JUNE)],  # a diagonal
        [("P", 500, 1), ("P", 495, 1)],
        [("C", 500, 1), ("P", 500, -1)],  # a synthetic share
        [("C", 480, 1), ("P", 520, 1)],  # the call below the put
        [("C", 500, 1), ("C", 500, 1, JUNE)],
        [("C", 500, 1), ("P", 500, -1, JUNE)],
        [("P", 480, -1), ("P", 485, 1), ("C", 515, 1), ("C", 520, -1)],  # a condor the other way
        [("P", 480, 1), ("P", 500, -1), ("C", 500, -1), ("C", 520, 1)],  # a butterfly
        [("P", 480, 1), ("P", 485, -1), ("C", 515, -2), ("C", 520, 2)],
        [100, ("P", 500, -1), ("P", 495, 1)],
    ],
)
def test_the_rest_have_no_plain_name(wanted):
    assert strategy(legs(*wanted)) is None


def test_an_empty_trade_and_a_future_with_an_option_have_no_name():
    assert strategy([]) is None
    future = holding(1, "MCL.F", 1, 60, "FUT", multiplier=100, expiry=MARCH)
    assert strategy([future, *legs(("C", 70, -1))]) is None


def test_legs_opened_in_one_minute_are_one_trade():
    held = legs(("P", 500, -1), ("P", 495, 1, JUNE), ("C", 520, 1))
    opened = [Opening(1, at("10:02"), -1), Opening(2, at("10:02"), 1), Opening(3, at("10:03"), 1)]
    assert groups(held, opened) == sets([1, 2], [3])


def test_a_fill_of_the_opposite_sign_links_nothing():
    held = legs(("P", 500, -1), ("P", 495, 1, JUNE))
    assert groups(held, [Opening(1, at("10:02"), 1), Opening(2, at("10:02"), 1)]) == sets([1], [2])


def test_a_fill_of_something_no_longer_held_links_nothing():
    held = legs(("P", 500, -1))
    assert groups(held, [Opening(1, at("10:02"), -1), Opening(9, at("10:02"), 1)]) == sets([1])


def test_two_tickers_opened_in_one_minute_are_two_trades():
    held = [shares(1, "SPY", 100, 500), shares(2, "QQQ", 100, 480)]
    opened = [Opening(1, at("10:02"), 100), Opening(2, at("10:02"), 100)]
    assert groups(held, opened) == sets([1], [2])


def test_shares_opened_at_another_minute_stay_out_of_a_spread():
    held = legs(100, ("P", 500, -1), ("P", 495, 1))
    opened = [Opening(1, at("9:45"), 100), Opening(2, at("10:02"), -1), Opening(3, at("10:02"), 1)]
    assert groups(held, opened) == sets([1], [2, 3])


def test_a_leg_shared_by_two_minutes_joins_all_of_it():
    held = legs(("P", 500, -2), ("P", 495, 1), ("P", 490, 1), ("P", 400, 1))
    opened = [
        Opening(1, at("10:02"), -1),
        Opening(2, at("10:02"), 1),
        Opening(1, at("11:30"), -1),
        Opening(3, at("11:30"), 1),
    ]
    assert groups(held, opened) == sets([1, 2, 3], [4])


@pytest.mark.parametrize(
    "wanted, expected",
    [
        ([("P", 500, -1), ("P", 495, 1)], [[1, 2]]),
        ([("P", 500, -1), ("P", 495, 2)], [[1], [2]]),  # sizes differ
        ([("P", 500, -1), ("C", 495, 1)], [[1], [2]]),
        ([("P", 500, -1), ("P", 495, 1, JUNE)], [[1], [2]]),
        ([("P", 500, -1), ("P", 495, -1)], [[1], [2]]),
        # One bought, two sold: each sold one has one partner, but the bought one has two.
        ([("P", 500, -1), ("P", 495, 1), ("P", 490, -1)], [[1], [2], [3]]),
        ([("P", 500, -1), ("P", 495, 1), ("C", 510, -1), ("C", 515, 1)], [[1, 2], [3, 4]]),
        ([100, ("C", 520, -1)], [[1, 2]]),
        ([200, ("C", 520, -1), ("C", 530, -1)], [[1, 2, 3]]),
        ([100, ("C", 520, -1), ("C", 530, -1)], [[1], [2], [3]]),  # all of them, or none
        ([99, ("C", 520, -1)], [[1], [2]]),
        ([-100, ("C", 520, -1)], [[1], [2]]),
        ([100, ("P", 480, -1)], [[1], [2]]),
        ([100, ("C", 520, 1)], [[1], [2]]),
        # The call sold is half of a spread, so it isn't alone.
        ([100, ("C", 520, -1), ("C", 530, 1)], [[1], [2, 3]]),
    ],
)
def test_without_a_record(wanted, expected):
    assert groups(legs(*wanted)) == sets(*expected)


def test_cover_counts_the_multiplier_not_a_hundred():
    held = [shares(1, "SPY", 100, 500), option(2, "SPY", "C", 520, -1, multiplier=150)]
    assert groups(held) == sets([1], [2])


@pytest.mark.parametrize("seed", range(20))
def test_every_holding_is_in_one_trade_whatever_the_order(seed):
    rng = random.Random(seed)
    for _ in range(100):
        held = [
            shares(k, rng.choice(("SPY", "QQQ")), rng.choice((-100, 50, 100, 200)), 500)
            if rng.random() < 0.25
            else option(
                k,
                rng.choice(("SPY", "QQQ")),
                rng.choice("CP"),
                rng.choice((490, 500, 510)),
                rng.choice((-2, -1, 1, 2)),
                expiry=rng.choice((MARCH, JUNE)),
            )
            for k in range(rng.randrange(8))
        ]
        opened = [
            Opening(rng.randrange(9), at(rng.choice(("10:02", "10:03"))), rng.choice((-1, 1)))
            for _ in range(rng.randrange(8))
        ]
        trades = link(held, opened)
        together = [h.con_id for trade in trades for h in trade]
        assert sorted(together) == [h.con_id for h in held]
        assert all(len({h.symbol for h in trade}) == 1 for trade in trades)
        expected = groups(held, opened)
        rng.shuffle(held)
        rng.shuffle(opened)
        assert groups(held, opened) == expected
        assert link(held, opened) == trades


def test_leg_names():
    assert leg_name(option(1, "QQQ", "C", 500.0, 1)) == "QQQ Mar 19 500 call"
    assert leg_name(option(1, "QQQ", "P", 22.5, 1)) == "QQQ Mar 19 22.5 put"
    assert leg_name(shares(1, "XIU.TO", 1, 40)) == "XIU"
    assert leg_name(holding(1, "MCL.F", 1, 60, "FUT", expiry=date(2027, 1, 19))) == "MCL Jan 19"
