"""Command-line interface for cronnext."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from . import __version__
from .core import (
    CronError, explain, format_delta, next_runs, parse, previous_runs, resolve_tz,
)


def _parse_from(text, tz):
    if text.lower() == "now":
        return datetime.now(tz)
    cleaned = text.strip().replace("Z", "+00:00").replace("z", "+00:00")
    try:
        dt = datetime.fromisoformat(cleaned)
    except ValueError:
        raise CronError(
            "cannot parse --from %r (use ISO format, e.g. 2026-12-20T09:00 or 'now')"
            % text) from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def build_parser():
    p = argparse.ArgumentParser(
        prog="cronnext",
        description="Explain a cron expression and show when it runs next.",
        epilog="examples:\n"
               "  cronnext '*/15 9-17 * * MON-FRI'\n"
               "  cronnext '0 0 29 2 *' --count 3 --tz Asia/Jakarta\n"
               "  cronnext '@daily' --prev --json\n"
               "  cronnext '30 2 * * *' --from 2026-03-08T00:00 --tz America/New_York",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("expression", help="cron expression, e.g. '*/15 9-17 * * MON-FRI' "
                                      "(quote it so the shell leaves * alone)")
    p.add_argument("-n", "--count", type=int, default=5,
                   help="how many run times to show (default: 5)")
    p.add_argument("--prev", action="store_true",
                   help="show previous run times instead of upcoming ones")
    p.add_argument("--from", dest="from_", metavar="ISO", default="now",
                   help="reference time in ISO format, or 'now' (default: now)")
    p.add_argument("--tz", metavar="ZONE", default=None,
                   help="IANA timezone for the schedule, e.g. Asia/Jakarta "
                        "(default: your local timezone)")
    p.add_argument("--json", action="store_true", help="machine-readable JSON output")
    p.add_argument("--check", action="store_true",
                   help="validate the expression only (exit 0 if valid)")
    p.add_argument("--no-explain", action="store_true",
                   help="skip the plain-English explanation line")
    p.add_argument("--version", action="version", version="cronnext " + __version__)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        expr = parse(args.expression)
        if args.check:
            if args.json:
                print(json.dumps({"expression": args.expression, "valid": True,
                                  "explanation": explain(expr)}))
            else:
                print("valid: %s" % explain(expr))
            return 0
        tz = resolve_tz(args.tz)
        reference = _parse_from(args.from_, tz)
        runs = (previous_runs if args.prev else next_runs)(
            expr, count=args.count, start=reference, tz=tz)
    except CronError as exc:
        print("cronnext: %s" % exc, file=sys.stderr)
        return 2

    tz_label = args.tz or str(reference.tzinfo)
    if args.json:
        print(json.dumps({
            "expression": args.expression,
            "explanation": explain(expr),
            "timezone": tz_label,
            "reference": reference.isoformat(),
            "direction": "previous" if args.prev else "next",
            "runs": [
                {
                    "time": run.isoformat(),
                    "weekday": run.strftime("%A"),
                    "delta_seconds": int((run - reference).total_seconds()),
                    "delta": format_delta((run - reference).total_seconds()),
                }
                for run in runs
            ],
        }, indent=2))
        return 0

    if not args.no_explain:
        print(explain(expr))
    label = "Previous" if args.prev else "Next"
    print("%s %d run%s (%s):" % (label, len(runs), "s" if len(runs) != 1 else "", tz_label))
    for run in runs:
        delta = format_delta((run - reference).total_seconds())
        print("  %s  %s  (%s)" % (run.strftime("%Y-%m-%d %H:%M:%S"),
                                  run.strftime("%a"), delta))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
