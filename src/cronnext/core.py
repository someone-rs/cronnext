"""Core cron parsing, explanation and schedule computation for cronnext.

Supports classic 5-field cron (minute hour day-of-month month day-of-week),
an optional leading seconds field (6 fields), @aliases, names (JAN, MON),
ranges, lists and steps. Day-of-month / day-of-week follow the classic
Vixie-cron rule: when BOTH are restricted, a day matches if EITHER matches.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

__all__ = [
    "CronError",
    "CronExpression",
    "parse",
    "explain",
    "next_runs",
    "previous_runs",
    "format_delta",
    "resolve_tz",
]

ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

MONTH_NAMES = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
DOW_NAMES = {
    "sun": 0, "sunday": 0, "mon": 1, "monday": 1, "tue": 2, "tues": 2,
    "tuesday": 2, "wed": 3, "wednesday": 3, "thu": 4, "thur": 4, "thurs": 4,
    "thursday": 4, "fri": 5, "friday": 5, "sat": 6, "saturday": 6,
}
MONTH_LABELS = ["", "January", "February", "March", "April", "May", "June",
                "July", "August", "September", "October", "November", "December"]
DOW_LABELS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


class CronError(ValueError):
    """Raised for an invalid cron expression or an impossible schedule."""


@dataclass(frozen=True)
class _Spec:
    name: str
    lo: int
    hi: int
    names: dict = field(default_factory=dict)


_SPECS_5 = [
    _Spec("minute", 0, 59),
    _Spec("hour", 0, 23),
    _Spec("day-of-month", 1, 31),
    _Spec("month", 1, 12, MONTH_NAMES),
    _Spec("day-of-week", 0, 7, DOW_NAMES),
]
_SPEC_SECOND = _Spec("second", 0, 59)


@dataclass(frozen=True)
class CronExpression:
    """A parsed cron expression. Sets hold every matching value per field."""

    original: str
    seconds: frozenset
    minutes: frozenset
    hours: frozenset
    dom: frozenset
    months: frozenset
    dow: frozenset
    has_seconds: bool = False
    dom_star: bool = True
    dow_star: bool = True
    field_texts: tuple = ()

    def day_matches(self, dt: datetime) -> bool:
        dom_ok = dt.day in self.dom
        dow_ok = (dt.weekday() + 1) % 7 in self.dow  # python Mon=0 -> cron Sun=0
        if self.dom_star and self.dow_star:
            return True
        if self.dom_star:
            return dow_ok
        if self.dow_star:
            return dom_ok
        return dom_ok or dow_ok  # the classic cron OR rule


def _value(token: str, spec: _Spec, whole: str) -> int:
    token = token.strip().lower()
    if token in spec.names:
        return spec.names[token]
    try:
        value = int(token)
    except ValueError:
        hint = ""
        if spec.names:
            hint = " (names like %s work too)" % ", ".join(
                sorted({k.upper() for k in spec.names if len(k) == 3}))
        raise CronError(
            "invalid %s value %r in %r%s" % (spec.name, token, whole, hint)) from None
    if not spec.lo <= value <= spec.hi:
        raise CronError(
            "%s value %d out of range %d-%d in %r"
            % (spec.name, value, spec.lo, spec.hi, whole))
    return value


def _parse_field(text: str, spec: _Spec) -> frozenset:
    values = set()
    for part in text.split(","):
        if not part:
            raise CronError("empty item in %s field %r" % (spec.name, text))
        base, slash, step_text = part.partition("/")
        step = 1
        if slash:
            try:
                step = int(step_text)
            except ValueError:
                raise CronError(
                    "invalid step %r in %s field %r" % (step_text, spec.name, text)) from None
            if step < 1:
                raise CronError(
                    "step must be >= 1 in %s field %r" % (spec.name, text))
        if base in ("*", "?"):
            lo, hi = spec.lo, spec.hi
            if spec.name == "day-of-week":
                hi = 6  # 7 is just an alias for Sunday (0)
        elif "-" in base:
            start_text, _, end_text = base.partition("-")
            lo = _value(start_text, spec, text)
            hi = _value(end_text, spec, text)
            if lo > hi:
                raise CronError(
                    "range %r in %s field goes backwards (%d > %d); "
                    "cron ranges do not wrap" % (base, spec.name, lo, hi))
        else:
            lo = _value(base, spec, text)
            hi = spec.hi if slash else lo
            if spec.name == "day-of-week" and slash and hi == 7:
                hi = 6
        values.update(range(lo, hi + 1, step))
    if spec.name == "day-of-week":
        values = {0 if v == 7 else v for v in values}
    if not values:
        raise CronError("%s field %r matches nothing" % (spec.name, text))
    return frozenset(values)


def parse(expression: str) -> CronExpression:
    """Parse a cron expression, raising CronError with a precise message."""
    if not isinstance(expression, str) or not expression.strip():
        raise CronError("empty cron expression")
    text = expression.strip()
    lowered = text.lower()
    if lowered == "@reboot":
        raise CronError("@reboot runs at startup; it has no calendar schedule")
    if lowered in ALIASES:
        text = ALIASES[lowered]
    elif text.startswith("@"):
        raise CronError(
            "unknown alias %r (known: %s)"
            % (text, ", ".join(sorted(ALIASES) + ["@reboot"])))
    fields = text.split()
    has_seconds = False
    if len(fields) == 6:
        has_seconds = True
        specs = [_SPEC_SECOND] + _SPECS_5
    elif len(fields) == 5:
        specs = _SPECS_5
    else:
        raise CronError(
            "expected 5 fields (minute hour day-of-month month day-of-week) "
            "or 6 with a leading seconds field, got %d: %r" % (len(fields), expression))
    parsed = [_parse_field(f, s) for f, s in zip(fields, specs)]
    if has_seconds:
        seconds, minutes, hours, dom, months, dow = parsed
        dom_text, dow_text = fields[3], fields[5]
    else:
        seconds = frozenset({0})
        minutes, hours, dom, months, dow = parsed
        dom_text, dow_text = fields[2], fields[4]
    return CronExpression(
        original=expression.strip(),
        seconds=seconds, minutes=minutes, hours=hours,
        dom=dom, months=months, dow=dow,
        has_seconds=has_seconds,
        dom_star=dom_text.startswith(("*", "?")),
        dow_star=dow_text.startswith(("*", "?")),
        field_texts=tuple(fields),
    )


# ---------------------------------------------------------------- explanation

def _join(items):
    items = list(items)
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _describe_set(values, labels=None, unit=""):
    """'Monday through Friday' / '1, 15 and 30' / 'every day' style text."""
    vals = sorted(values)
    def label(v):
        return labels[v] if labels else str(v)
    if len(vals) > 2 and vals == list(range(vals[0], vals[-1] + 1)):
        return "%s through %s" % (label(vals[0]), label(vals[-1]))
    return _join(label(v) for v in vals)


def _step_of(text):
    """Return n for a plain '*/n' field, else None."""
    if text.startswith("*/"):
        try:
            return int(text[2:])
        except ValueError:
            return None
    return None


def explain(expr) -> str:
    """Explain a cron expression (string or CronExpression) in plain English."""
    if isinstance(expr, str):
        expr = parse(expr)
    texts = expr.field_texts
    if expr.has_seconds:
        sec_t, min_t, hour_t, dom_t, month_t, dow_t = texts
    else:
        sec_t, (min_t, hour_t, dom_t, month_t, dow_t) = None, texts

    # --- time of day
    if len(expr.minutes) == 1 and len(expr.hours) == 1:
        when = "At %02d:%02d" % (next(iter(expr.hours)), next(iter(expr.minutes)))
        if expr.has_seconds and len(expr.seconds) == 1:
            when += ":%02d" % next(iter(expr.seconds))
    elif min_t == "*" and hour_t == "*":
        when = "Every minute"
    elif _step_of(min_t) and hour_t == "*":
        when = "Every %d minutes" % _step_of(min_t)
    elif len(expr.minutes) == 1 and hour_t == "*":
        when = "At minute %d past every hour" % next(iter(expr.minutes))
    elif min_t == "*" and len(expr.hours) == 1:
        when = "Every minute of hour %02d" % next(iter(expr.hours))
    elif _step_of(hour_t) and len(expr.minutes) == 1:
        when = "At minute %d past every %d hours" % (
            next(iter(expr.minutes)), _step_of(hour_t))
    else:
        when = "At minute %s past hour %s" % (
            _describe_set(expr.minutes), _describe_set(expr.hours))
    if expr.has_seconds and len(expr.seconds) != 1:
        if sec_t == "*":
            when += ", every second"
        elif _step_of(sec_t):
            when += ", every %d seconds" % _step_of(sec_t)

    # --- day
    dom_part = dow_part = None
    if not expr.dom_star:
        if len(expr.dom) == 1:
            dom_part = "on day %d of the month" % next(iter(expr.dom))
        else:
            dom_part = "on days %s of the month" % _describe_set(expr.dom)
    if not expr.dow_star:
        if expr.dow == frozenset({0, 6}):
            dow_part = "on Saturdays and Sundays"
        elif expr.dow == frozenset({1, 2, 3, 4, 5}):
            dow_part = "Monday through Friday"
        elif len(expr.dow) == 1:
            dow_part = "on %ss" % DOW_LABELS[next(iter(expr.dow))]
        else:
            # display Monday-first for readability
            ordered = sorted(expr.dow, key=lambda d: (d + 6) % 7)
            if len(ordered) > 2 and ordered == list(range(ordered[0], ordered[-1] + 1)):
                dow_part = "%s through %s" % (
                    DOW_LABELS[ordered[0]], DOW_LABELS[ordered[-1]])
            else:
                dow_part = "on " + _join(DOW_LABELS[d] + "s" for d in ordered)
    if dom_part and dow_part:
        day = "%s, or %s (cron matches if either does)" % (dom_part, dow_part)
    elif dom_part or dow_part:
        day = dom_part or dow_part
    else:
        day = "every day"

    # --- month
    month = ""
    if month_t != "*":
        if _step_of(month_t):
            month = ", every %d months" % _step_of(month_t)
        elif len(expr.months) == 1:
            month = ", in %s" % MONTH_LABELS[next(iter(expr.months))]
        else:
            month = ", in %s" % _describe_set(expr.months, MONTH_LABELS)

    return "%s, %s%s." % (when, day, month)


# ------------------------------------------------------------------ schedules

_MAX_YEARS = 10


def _next_naive(expr: CronExpression, after: datetime) -> datetime:
    """First matching naive wall-clock time strictly after `after`."""
    step = timedelta(seconds=1) if expr.has_seconds else timedelta(minutes=1)
    if expr.has_seconds:
        cand = after.replace(microsecond=0) + step
    else:
        cand = after.replace(second=0, microsecond=0) + step
    deadline_year = after.year + _MAX_YEARS
    while cand.year <= deadline_year:
        if cand.month not in expr.months:
            year, month = (cand.year + 1, 1) if cand.month == 12 else (cand.year, cand.month + 1)
            cand = cand.replace(year=year, month=month, day=1, hour=0, minute=0, second=0)
        elif not expr.day_matches(cand):
            cand = (cand + timedelta(days=1)).replace(hour=0, minute=0, second=0)
        elif cand.hour not in expr.hours:
            cand = (cand + timedelta(hours=1)).replace(minute=0, second=0)
        elif cand.minute not in expr.minutes:
            cand = (cand + timedelta(minutes=1)).replace(second=0)
        elif cand.second not in expr.seconds:
            cand = cand + timedelta(seconds=1)
        else:
            return cand
    raise CronError(
        "no occurrence within %d years — check for impossible dates "
        "like February 30 (%r)" % (_MAX_YEARS, expr.original))


def _prev_naive(expr: CronExpression, before: datetime) -> datetime:
    step = timedelta(seconds=1) if expr.has_seconds else timedelta(minutes=1)
    if expr.has_seconds:
        cand = before.replace(microsecond=0) - step
    else:
        cand = before.replace(second=0, microsecond=0) - step
        if before.second or before.microsecond:
            cand = before.replace(second=0, microsecond=0)
    deadline_year = before.year - _MAX_YEARS
    while cand.year >= deadline_year:
        if cand.month not in expr.months:
            year, month = (cand.year - 1, 12) if cand.month == 1 else (cand.year, cand.month - 1)
            last = calendar.monthrange(year, month)[1]
            cand = cand.replace(year=year, month=month, day=last,
                                hour=23, minute=59, second=59)
        elif not expr.day_matches(cand):
            cand = (cand - timedelta(days=1)).replace(hour=23, minute=59, second=59)
        elif cand.hour not in expr.hours:
            cand = (cand - timedelta(hours=1)).replace(minute=59, second=59)
        elif cand.minute not in expr.minutes:
            cand = (cand - timedelta(minutes=1)).replace(second=59)
        elif cand.second not in expr.seconds:
            cand = cand - timedelta(seconds=1)
        else:
            return cand
    raise CronError(
        "no occurrence within %d years before that date (%r)"
        % (_MAX_YEARS, expr.original))


def resolve_tz(name):
    """Resolve a timezone name ('UTC', 'Asia/Jakarta', ...) to a tzinfo."""
    if name is None:
        return datetime.now().astimezone().tzinfo
    if name.upper() in ("UTC", "GMT", "Z"):
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise CronError(
            "unknown timezone %r (use an IANA name like 'Asia/Jakarta' or 'UTC'; "
            "on Windows you may need `pip install tzdata`)" % name) from None


def _attach(naive: datetime, tz: tzinfo):
    """Attach tz to a wall-clock time; return None if it never occurs (DST gap)."""
    aware = naive.replace(tzinfo=tz, fold=0)
    round_trip = aware.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None)
    if round_trip != naive:
        return None  # skipped by a spring-forward transition
    return aware


def _runs(expr, count, start, tz, forward):
    if isinstance(expr, str):
        expr = parse(expr)
    if count < 1:
        raise CronError("count must be >= 1")
    tz = tz or (start.tzinfo if start is not None else None) or resolve_tz(None)
    if start is None:
        start = datetime.now(tz)
    elif start.tzinfo is None:
        start = start.replace(tzinfo=tz)
    cursor = start.astimezone(tz).replace(tzinfo=None)
    out = []
    guard = 0
    while len(out) < count:
        guard += 1
        if guard > count * 4 + 100:
            raise CronError("could not resolve schedule around DST transitions")
        naive = _next_naive(expr, cursor) if forward else _prev_naive(expr, cursor)
        cursor = naive
        aware = _attach(naive, tz)
        if aware is None:
            continue  # nonexistent local time; keep searching
        if forward and aware <= start:
            continue
        if not forward and aware >= start:
            continue
        out.append(aware)
    return out


def next_runs(expr, count=5, start=None, tz=None):
    """Next `count` run times (aware datetimes) strictly after `start`."""
    return _runs(expr, count, start, tz, forward=True)


def previous_runs(expr, count=5, start=None, tz=None):
    """Previous `count` run times (aware datetimes) strictly before `start`,
    most recent first."""
    return _runs(expr, count, start, tz, forward=False)


def format_delta(seconds: float) -> str:
    """Human relative time: 'in 2d 3h', 'in 25m', '40s ago', 'now'."""
    total = int(round(abs(seconds)))
    if total == 0:
        return "now"
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append("%dd" % days)
    if hours:
        parts.append("%dh" % hours)
    if minutes and not days:
        parts.append("%dm" % minutes)
    if secs and not days and not hours:
        parts.append("%ds" % secs)
    text = " ".join(parts[:2])
    return "in " + text if seconds > 0 else text + " ago"
