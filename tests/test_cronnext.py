import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from cronnext import CronError, explain, format_delta, next_runs, parse, previous_runs
from cronnext.cli import main

UTC = timezone.utc
# 2026-12-20 is a Sunday.
SUN = datetime(2026, 12, 20, 10, 51, tzinfo=UTC)


def iso(runs):
    return [r.strftime("%Y-%m-%d %H:%M:%S") for r in runs]


# ------------------------------------------------------------------ parsing

def test_parse_basic_fields():
    e = parse("*/15 9-17 * * MON-FRI")
    assert e.minutes == {0, 15, 30, 45}
    assert e.hours == set(range(9, 18))
    assert e.dow == {1, 2, 3, 4, 5}
    assert e.dom_star and not e.dow_star


def test_parse_lists_steps_and_offset_step():
    assert parse("5/20 * * * *").minutes == {5, 25, 45}
    assert parse("0 0 1,15 * *").dom == {1, 15}
    assert parse("0 0 * JAN-MAR *").months == {1, 2, 3}
    assert parse("0 0 * * 7").dow == {0}  # 7 == Sunday
    assert parse("0 0 * * 5-7").dow == {5, 6, 0}
    assert parse("0 0 ? * MON").dom_star


def test_parse_aliases_and_seconds():
    assert parse("@daily").hours == {0}
    assert parse("@hourly").minutes == {0}
    assert parse("@weekly").dow == {0}
    e = parse("30 */10 * * * *")
    assert e.has_seconds and e.seconds == {30} and e.minutes == {0, 10, 20, 30, 40, 50}


@pytest.mark.parametrize("expr,needle", [
    ("", "empty"),
    ("* * * *", "expected 5 fields"),
    ("61 * * * *", "minute value 61 out of range"),
    ("* 24 * * *", "hour value 24 out of range"),
    ("* * 0 * *", "day-of-month value 0 out of range"),
    ("* * * 13 *", "month value 13 out of range"),
    ("* * * * 8", "day-of-week value 8 out of range"),
    ("*/0 * * * *", "step must be >= 1"),
    ("*/x * * * *", "invalid step"),
    ("50-10 * * * *", "goes backwards"),
    ("* * * FOO *", "invalid month value"),
    ("@reboot", "no calendar schedule"),
    ("@sometimes", "unknown alias"),
    ("1,,2 * * * *", "empty item"),
])
def test_parse_errors_are_precise(expr, needle):
    with pytest.raises(CronError, match=needle.replace("*", r"\*")):
        parse(expr)


# ------------------------------------------------------------------ explain

@pytest.mark.parametrize("expr,expected", [
    ("*/15 9-17 * * MON-FRI",
     "At minute 0, 15, 30 and 45 past hour 9 through 17, Monday through Friday."),
    ("30 9 * * *", "At 09:30, every day."),
    ("0 0 1 * *", "At 00:00, on day 1 of the month."),
    ("0 0 * * 0", "At 00:00, on Sundays."),
    ("0 0 * * 0,6", "At 00:00, on Saturdays and Sundays."),
    ("* * * * *", "Every minute, every day."),
    ("*/5 * * * *", "Every 5 minutes, every day."),
    ("0 */6 * * *", "At minute 0 past every 6 hours, every day."),
    ("0 0 29 2 *", "At 00:00, on day 29 of the month, in February."),
    ("@monthly", "At 00:00, on day 1 of the month."),
    ("0 9 1 * MON",
     "At 09:00, on day 1 of the month, or on Mondays (cron matches if either does)."),
])
def test_explain(expr, expected):
    assert explain(expr) == expected


# ---------------------------------------------------------------- schedules

def test_next_weekday_business_hours():
    runs = next_runs("*/15 9-17 * * MON-FRI", 3, start=SUN, tz=UTC)
    assert iso(runs) == ["2026-12-21 09:00:00", "2026-12-21 09:15:00",
                         "2026-12-21 09:30:00"]


def test_next_is_strictly_after_start():
    start = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
    assert iso(next_runs("0 9 * * *", 1, start=start, tz=UTC)) == ["2026-12-22 09:00:00"]


def test_dom_dow_or_rule():
    # 1st of month OR Monday: from Sunday 2026-12-20, Monday 21st comes first,
    # then Monday 28th, then Friday Jan 1st (dom match, not a Monday).
    runs = next_runs("0 9 1 * MON", 3, start=SUN, tz=UTC)
    assert iso(runs) == ["2026-12-21 09:00:00", "2026-12-28 09:00:00",
                         "2027-01-01 09:00:00"]


def test_star_step_dom_uses_and_rule():
    # */2 in dom counts as a star, so dow governs alone (Vixie rule):
    # Mondays only, even when the date is even.
    runs = next_runs("0 9 */2 * MON", 2, start=SUN, tz=UTC)
    assert iso(runs) == ["2026-12-21 09:00:00", "2026-12-28 09:00:00"]


def test_leap_day_and_impossible_date():
    runs = next_runs("0 0 29 2 *", 2, start=datetime(2026, 1, 1, tzinfo=UTC), tz=UTC)
    assert iso(runs) == ["2028-02-29 00:00:00", "2032-02-29 00:00:00"]
    with pytest.raises(CronError, match="no occurrence"):
        next_runs("0 0 30 2 *", 1, start=SUN, tz=UTC)


def test_month_end_skips_short_months():
    runs = next_runs("0 0 31 * *", 3, start=datetime(2026, 1, 15, tzinfo=UTC), tz=UTC)
    assert iso(runs) == ["2026-01-31 00:00:00", "2026-03-31 00:00:00",
                         "2026-05-31 00:00:00"]


def test_previous_runs():
    runs = previous_runs("0 9 * * MON-FRI", 3, start=SUN, tz=UTC)
    assert iso(runs) == ["2026-12-18 09:00:00", "2026-12-17 09:00:00",
                         "2026-12-16 09:00:00"]


def test_previous_with_seconds_field():
    start = datetime(2026, 12, 20, 10, 51, 20, tzinfo=UTC)
    assert iso(next_runs("30 * * * * *", 1, start=start, tz=UTC)) == \
        ["2026-12-20 10:51:30"]
    assert iso(previous_runs("30 * * * * *", 1, start=start, tz=UTC)) == \
        ["2026-12-20 10:50:30"]


def test_timezone_conversion():
    jakarta = ZoneInfo("Asia/Jakarta")
    runs = next_runs("0 9 * * *", 1, start=SUN, tz=jakarta)
    # 09:00 Jakarta is 02:00 UTC; SUN 10:51 UTC is 17:51 Jakarta, so tomorrow.
    assert runs[0].strftime("%Y-%m-%d %H:%M %Z") == "2026-12-21 09:00 WIB"
    assert runs[0].astimezone(UTC).hour == 2


def test_dst_spring_forward_skips_nonexistent_time():
    ny = ZoneInfo("America/New_York")
    # 2026-03-08: clocks jump 02:00 -> 03:00, so 02:30 never happens.
    start = datetime(2026, 3, 7, 12, 0, tzinfo=ny)
    runs = next_runs("30 2 * * *", 2, start=start, tz=ny)
    assert [r.strftime("%Y-%m-%d %H:%M") for r in runs] == \
        ["2026-03-09 02:30", "2026-03-10 02:30"]


def test_dst_fall_back_runs_once():
    ny = ZoneInfo("America/New_York")
    # 2026-11-01: 01:30 happens twice; cronnext reports it once.
    start = datetime(2026, 10, 31, 12, 0, tzinfo=ny)
    runs = next_runs("30 1 * * *", 2, start=start, tz=ny)
    assert [r.strftime("%Y-%m-%d %H:%M") for r in runs] == \
        ["2026-11-01 01:30", "2026-11-02 01:30"]


def test_count_must_be_positive():
    with pytest.raises(CronError):
        next_runs("* * * * *", 0, start=SUN, tz=UTC)


@pytest.mark.parametrize("seconds,expected", [
    (0, "now"), (40, "in 40s"), (1500, "in 25m"), (8100, "in 2h 15m"),
    (90000, "in 1d 1h"), (-3600, "1h ago"), (-90000, "1d 1h ago"),
])
def test_format_delta(seconds, expected):
    assert format_delta(seconds) == expected


# ---------------------------------------------------------------------- CLI

def test_cli_text_output(capsys):
    rc = main(["*/15 9-17 * * MON-FRI", "-n", "2",
               "--from", "2026-12-20T10:51", "--tz", "UTC"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Monday through Friday" in out
    assert "2026-12-21 09:00:00  Mon" in out


def test_cli_json_and_check(capsys):
    assert main(["@daily", "--check", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["valid"] is True

    assert main(["0 9 * * *", "-n", "1", "--json",
                 "--from", "2026-12-20T10:51+00:00", "--tz", "UTC"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["runs"][0]["time"] == "2026-12-21T09:00:00+00:00"
    assert data["runs"][0]["weekday"] == "Monday"
    assert data["runs"][0]["delta_seconds"] > 0


def test_cli_prev_and_errors(capsys):
    assert main(["0 9 * * *", "--prev", "-n", "1",
                 "--from", "2026-12-20T10:51", "--tz", "UTC"]) == 0
    assert "2026-12-20 09:00:00" in capsys.readouterr().out
    assert main(["61 * * * *"]) == 2
    assert "out of range" in capsys.readouterr().err
    assert main(["0 9 * * *", "--tz", "Mars/Olympus"]) == 2
    assert main(["0 9 * * *", "--from", "next tuesday-ish"]) == 2


def test_cli_subprocess_module_entrypoint():
    proc = subprocess.run(
        [sys.executable, "-m", "cronnext", "0 0 29 2 *", "-n", "1",
         "--from", "2026-01-01T00:00", "--tz", "UTC"],
        capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": "src"})
    assert proc.returncode == 0
    assert "2028-02-29" in proc.stdout
