import re
from datetime import UTC, date, datetime
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from app.broker.ibkr import Bar
from app.markets import yields

FIXTURES = Path(__file__).parent / "fixtures"
NOMINAL = (FIXTURES / "treasury_nominal.csv").read_bytes()
REAL = (FIXTURES / "treasury_real.csv").read_bytes()
NOTHING = {"US2Y": [], "US10Y": [], "US10R": []}
TODAY = date(2027, 1, 1)


def dated(file: bytes, year: int) -> bytes:
    """The same yields, as if they were that year's."""
    return re.sub(rb"/\d{4},", b"/%d," % year, file)


def answers(nominal=NOMINAL, real=REAL):
    def get(url: str) -> bytes:
        answer = real if "type=daily_treasury_real_yield_curve&" in url else nominal
        if isinstance(answer, Exception):
            raise answer
        return answer

    return get


def refused(code: int) -> HTTPError:
    page = BytesIO(b"<!doctype html>")
    return HTTPError("https://home.treasury.gov", code, "no", Message(), page)


def test_both_files_are_asked_for_by_year():
    asked = []

    def get(url: str) -> bytes:
        asked.append(url)
        return answers(real=dated(REAL, 2026))(url)

    yields.fetch(2026, get)
    base = (
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        "daily-treasury-rates.csv/2026/all?type="
    )
    rest = "&field_tdr_date_value=2026&page&_format=csv"
    assert asked == [
        base + "daily_treasury_yield_curve" + rest,
        base + "daily_treasury_real_yield_curve" + rest,
    ]


def test_both_spellings_are_read_oldest_first():
    found = yields.fetch(2026, answers(real=dated(REAL, 2026)))
    assert found["US2Y"] == [
        (date(2026, 1, 2), 3.47),
        (date(2026, 1, 5), 3.46),
        (date(2026, 12, 22), 4.85),
        (date(2026, 12, 23), 4.86),
    ]
    assert [value for _, value in found["US10Y"]] == [4.19, 4.17, 5.02, 5.03]
    # negative real yields, and the last line with no newline after it
    assert found["US10R"] == [
        (date(2026, 1, 4), -1.08),
        (date(2026, 1, 5), -1.07),
        (date(2026, 12, 29), -0.98),
        (date(2026, 12, 30), -1.06),
    ]


def test_columns_are_found_by_name():
    fewer = b'Date,"1 Mo","2 Yr","10 Yr"\n12/31/2021,0.06,0.73,1.52'
    found = yields.fetch(2021, answers(nominal=fewer))
    assert found["US2Y"] == [(date(2021, 12, 31), 0.73)]
    assert found["US10Y"] == [(date(2021, 12, 31), 1.52)]


def test_an_empty_cell_is_skipped_and_zero_is_kept():
    some = b'Date,"2 Yr","10 Yr"\n01/05/2021,,0.96\n01/04/2021,0.00,'
    found = yields.fetch(2021, answers(nominal=some))
    assert found["US2Y"] == [(date(2021, 1, 4), 0.0)]
    assert found["US10Y"] == [(date(2021, 1, 5), 0.96)]


def test_a_blank_line_is_passed_over():
    gaps = b'Date,"2 Yr","10 Yr"\n\n01/05/2021,0.12,0.96\n  \n01/04/2021,0.11,0.93\n\n'
    found = yields.fetch(2021, answers(nominal=gaps))
    assert [value for _, value in found["US2Y"]] == [0.11, 0.12]


@pytest.mark.parametrize(
    "bad",
    [
        b"",
        b"<!doctype html><html lang=en-us><title>Down for repairs</title></html>",
        b"\xff\xfe\x00",
        b'Date,"2 Yr"\n01/04/2021,0.11',  # a column is missing
        b'Date,"2 Yr","10 Yr"\n2021-01-04,0.11,0.93',
        b'Date,"2 Yr","10 Yr"\n01/04/2021,N/A,0.93',
        b'Date,"2 Yr","10 Yr"\n01/04/2021,nan,0.93',
        b'Date,"2 Yr","10 Yr"\n01/04/2021,0.11',  # a line cut short
        b'Date,"2 Yr","10 Yr"\n01/04/2021,0.11,0.93\n01/04/2021,0.12,0.94',  # one day twice
        b'Date,"2 Yr","10 Yr"\n12/31/2020,0.11,0.93',  # another year
        b'Date,"2 Yr","10 Yr"\n' + b"01/04/2021,0.11,0.93\n" * 60_000,
        refused(404),  # a year that is over has its yields
        refused(500),
    ],
)
def test_a_bad_answer_raises_one_plain_sentence(bad):
    with pytest.raises(yields.YieldError) as caught:
        yields.fetch(2021, answers(nominal=bad), today=TODAY)
    assert str(caught.value) == (
        "The Treasury's yields aren't readable right now, so try again later."
    )


@pytest.mark.parametrize("error", [URLError("no route"), TimeoutError()])
def test_no_answer_says_to_check_the_internet(error):
    with pytest.raises(yields.YieldError, match="^The app couldn't reach the Treasury, "):
        yields.fetch(2021, answers(dated(NOMINAL, 2021), error))


@pytest.mark.parametrize("year", [2027, 2028])
def test_a_year_with_no_yields_yet_is_empty(year):
    assert yields.fetch(year, answers(refused(404), refused(404)), today=TODAY) == NOTHING


def test_one_file_of_a_new_year_can_come_before_the_other():
    found = yields.fetch(2027, answers(dated(NOMINAL, 2027), refused(404)), today=TODAY)
    assert found["US2Y"] and found["US10R"] == []


def test_a_new_year_can_still_be_at_fault():
    with pytest.raises(yields.YieldError):
        yields.fetch(2027, answers(refused(503)), today=TODAY)


def test_the_download_has_a_time_limit_and_names_no_one(monkeypatch):
    seen = {}

    def urlopen(request, timeout):
        seen.update(agent=request.get_header("User-agent"), timeout=timeout)
        reply = BytesIO(NOMINAL)
        reply.length = 0
        return reply

    monkeypatch.setattr(yields, "urlopen", urlopen)
    assert yields._download("https://home.treasury.gov/x") == NOMINAL
    assert seen == {"agent": "yield-reader/1.0", "timeout": 60}


def test_a_download_that_stops_early_is_refused(monkeypatch):
    def urlopen(request, timeout):
        reply = BytesIO(NOMINAL)
        reply.length = 100  # what the server said was still to come
        return reply

    monkeypatch.setattr(yields, "urlopen", urlopen)
    with pytest.raises(OSError):
        yields._download("https://home.treasury.gov/x")


def test_as_bars_gives_daily_bars_oldest_first():
    rows = [(date(2021, 1, 5), -1.07), (date(2021, 1, 4), 0.0)]
    first = int(datetime(2021, 1, 4, tzinfo=UTC).timestamp())
    assert yields.as_bars(rows) == [
        Bar(first, 0.0, 0.0, 0.0, 0.0, None),
        Bar(first + 86_400, -1.07, -1.07, -1.07, -1.07, None),
    ]


def test_without_today_the_year_is_judged_by_the_clock():
    missing = answers(refused(404), refused(404))
    assert yields.fetch(9999, missing) == NOTHING
    with pytest.raises(yields.YieldError):
        yields.fetch(1990, missing)
