#!/usr/bin/env bash
# cronnext demo — fixed reference time so output is reproducible.
set -e
FROM="--from 2026-12-20T10:51"
echo "\$ cronnext '*/15 9-17 * * MON-FRI' -n 3 --tz Asia/Jakarta"
cronnext '*/15 9-17 * * MON-FRI' -n 3 $FROM --tz Asia/Jakarta
echo
echo "\$ cronnext '0 9 1 * MON' -n 3 --tz UTC   # the OR rule"
cronnext '0 9 1 * MON' -n 3 $FROM --tz UTC
echo
echo "\$ cronnext '0 0 29 2 *' -n 2 --tz UTC    # leap day only"
cronnext '0 0 29 2 *' -n 2 $FROM --tz UTC
echo
echo "\$ cronnext '@daily' --prev -n 2 --tz UTC"
cronnext '@daily' --prev -n 2 $FROM --tz UTC
