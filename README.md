# cronnext

**Explain a cron expression in plain English and show when it runs next — timezone- and DST-aware, stdlib-only.**

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](pyproject.toml)

You inherited a crontab. One line reads `0 9 1 * MON`. Does it run on the
1st of the month, on Mondays, or only when the 1st *is* a Monday? (Answer:
both — cron's famous OR rule.) cronnext tells you what an expression means
and exactly when it fires, in your timezone, without opening a website.

```console
$ cronnext '*/15 9-17 * * MON-FRI' -n 3 --tz Asia/Jakarta
At minute 0, 15, 30 and 45 past hour 9 through 17, Monday through Friday.
Next 3 runs (Asia/Jakarta):
  2026-12-21 09:00:00  Mon  (in 22h 9m)
  2026-12-21 09:15:00  Mon  (in 22h 24m)
  2026-12-21 09:30:00  Mon  (in 22h 39m)
```

## Install

```console
$ pip install cronnext        # or: pipx install cronnext
```

Python 3.9+, zero dependencies. (On Windows, named timezones may need
`pip install tzdata`.)

## Usage

```console
$ cronnext '0 9 1 * MON' -n 3 --tz UTC
At 09:00, on day 1 of the month, or on Mondays (cron matches if either does).
Next 3 runs (UTC):
  2026-12-21 09:00:00  Mon  (in 22h 9m)
  2026-12-28 09:00:00  Mon  (in 7d 22h)
  2027-01-01 09:00:00  Fri  (in 11d 22h)

$ cronnext '0 0 29 2 *' -n 2 --tz UTC      # leap day only
At 00:00, on day 29 of the month, in February.
Next 2 runs (UTC):
  2028-02-29 00:00:00  Tue  (in 435d 13h)
  2032-02-29 00:00:00  Sun  (in 1896d 13h)

$ cronnext '@daily' --prev -n 2             # when did it last run?
At 00:00, every day.
Previous 2 runs (UTC):
  2026-12-20 00:00:00  Sun  (10h 51m ago)
  2026-12-19 00:00:00  Sat  (1d 10h ago)

$ cronnext '61 * * * *' --check             # validate, with a real error
cronnext: minute value 61 out of range 0-59 in '61'
$ echo $?
2
```

Options:

| Flag | What it does |
| --- | --- |
| `-n, --count N` | how many run times to show (default 5) |
| `--prev` | previous run times instead of upcoming ones |
| `--from ISO` | reference time (`2026-12-20T09:00`, with offset, or `now`) |
| `--tz ZONE` | IANA timezone the schedule lives in (default: local) |
| `--json` | machine-readable output for scripts |
| `--check` | validate only; exit 0 if the expression is valid |
| `--no-explain` | skip the plain-English line |

Exit codes: `0` ok, `2` invalid expression / timezone / reference time.

## What it understands

- Classic 5 fields: `minute hour day-of-month month day-of-week`
- Optional leading **seconds** field (6 fields): `30 */10 * * * *`
- Aliases: `@hourly`, `@daily`, `@midnight`, `@weekly`, `@monthly`,
  `@yearly` / `@annually` (`@reboot` is explained, not scheduled)
- Names: `JAN`–`DEC`, `SUN`–`SAT` (full names work too), Sunday as `0` or `7`
- Lists, ranges and steps: `1,15`, `9-17`, `*/15`, `5/20`, `9-17/2`
- `?` as a wildcard in day fields (Quartz-style)

And the parts people actually get wrong:

- **The day-of-month / day-of-week OR rule** — when both are restricted, a
  day matches if *either* does. cronnext says so in the explanation and
  schedules accordingly. A `*/2` day field still counts as a star, exactly
  like Vixie cron.
- **DST** — a 02:30 job on spring-forward day is skipped (that time never
  happens); on fall-back day it runs once, not twice.
- **Impossible dates** — `0 0 30 2 *` fails loudly instead of hanging;
  February 29 and "the 31st" skip short months correctly.

## Library use

```python
from datetime import datetime, timezone
from cronnext import explain, next_runs, previous_runs, parse, CronError

explain("*/15 9-17 * * MON-FRI")
# 'At minute 0, 15, 30 and 45 past hour 9 through 17, Monday through Friday.'

next_runs("0 9 * * MON", 3, tz=timezone.utc)          # aware datetimes
previous_runs("@daily", 2)                            # most recent first
parse("0 0 * * 7").dow                                # frozenset({0})
```

## Development

```console
$ pip install -e .
$ python -m pytest        # 51 tests: parsing, explaining, OR rule, DST, CLI
$ bash demo/demo.sh       # the examples above, from a fixed reference time
```

## License

MIT — see [LICENSE](LICENSE).
