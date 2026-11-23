#!/usr/bin/env python3
"""
Build a Backtrader funding-rate backtest CSV per symbol.

For each symbol, merges:
  - 1h Klines      (OHLCV + quote_volume, count, taker buy volume/quote)
  - 1h Mark Price  (mark_price_open / mark_price_close from markPrice Klines)
  - 8h Funding Rate (current_funding_rate, placed on the 00:00/08:00/16:00 UTC
                     settlement hour; 0 on all other hours)

Output columns (matching the article's reference format):
  datetime, open, high, low, close, volume, quote_volume, count,
  taker_buy_volume, taker_buy_quote_volume,
  mark_price_open, mark_price_close, current_funding_rate

The 1h Kline timestamps drive the time axis. Missing mark-price intervals
(source data gaps) are left blank. Datetime is formatted M/D/YYYY H:MM in UTC,
e.g. 1/1/2020 0:00.
"""

import argparse
import csv
import glob
import os
import re
import zipfile
from datetime import datetime, timezone


DATE_RE = re.compile(r'(\d{4}-\d{2}-\d{2})\.zip$')


def iter_rows(zip_pattern):
    """Yield (hour_epoch_ms, raw_csv_line) over all zips matching pattern."""
    for zip_path in sorted(glob.glob(zip_pattern)):
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if not name.endswith('.csv'):
                    continue
                with zf.open(name) as fh:
                    for raw in fh:
                        line = raw.decode('utf-8').rstrip('\r\n')
                        if not line:
                            continue
                        first = line.split(',', 1)[0]
                        if not first.isdigit():  # skip header line
                            continue
                        yield int(first), line


def load_klines(symbol, base, interval='1h'):
    # open_time, open, high, low, close, volume, close_time,
    # quote_volume, count, taker_buy_base, taker_buy_quote, ignore
    out = {}
    pattern = os.path.join(base, 'daily', 'klines', symbol, interval, '*.zip')
    for ts, line in iter_rows(pattern):
        c = line.split(',')
        if len(c) < 11:
            continue
        out[ts] = (
            c[1], c[2], c[3], c[4], c[5],  # open high low close volume
            c[7], c[8], c[9], c[10],        # quote_volume count taker_buy_vol taker_buy_quote
        )
    return out


def load_markprice(symbol, base, interval='1h'):
    # markPrice kline has same 12-col layout; open=idx1, close=idx4
    out = {}
    pattern = os.path.join(base, 'daily', 'markPriceKlines', symbol, interval, '*.zip')
    for ts, line in iter_rows(pattern):
        c = line.split(',')
        if len(c) < 5:
            continue
        out[ts] = (c[1], c[4])  # mark_price_open, mark_price_close
    return out


def load_funding(path, base):
    # merged funding rate CSV: calc_time, funding_interval_hours, last_funding_rate
    if not os.path.exists(path):
        alt = os.path.join(base, 'merged', f'{os.path.basename(path)}')
        path = alt
    rates = {}
    with open(path, encoding='utf-8') as fh:
        r = csv.reader(fh)
        next(r, None)  # header
        for row in r:
            if not row or not row[0].isdigit():
                continue
            ts = int(row[0])
            hour = ts // 3_600_000 * 3_600_000  # normalize ms noise to the hour
            rates[hour] = row[2]
    return rates


def build(symbol, base, funding_file, out_path, interval='1h'):
    klines = load_klines(symbol, base, interval)
    marks = load_markprice(symbol, base, interval)
    funding = load_funding(funding_file, base)

    header = [
        'datetime', 'open', 'high', 'low', 'close', 'volume', 'quote_volume',
        'count', 'taker_buy_volume', 'taker_buy_quote_volume',
        'mark_price_open', 'mark_price_close', 'current_funding_rate',
    ]

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    tmp = out_path + '.tmp'
    n = 0
    funding_hits = 0
    mark_missing = 0
    with open(tmp, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(header)
        for ts in sorted(klines):
            o, h, l, c, v, qv, cnt, tbv, tbq = klines[ts]
            dt = datetime.fromtimestamp(ts / 1000, timezone.utc)
            datetime_str = f'{dt.month}/{dt.day}/{dt.year} {dt.hour}:{dt.minute:02d}'

            if ts in marks:
                mpo, mpc = marks[ts]
            else:
                mpo, mpc = '', ''
                mark_missing += 1

            # Funding is placed only on the exact settlement bar:
            # 1h -> the 00/08/16 hour; 1m -> the 00/08/16 o'clock minute.
            key = ts if interval == '1m' else ts // 3_600_000 * 3_600_000
            rate = funding.get(key, '0')
            if key in funding:
                funding_hits += 1

            w.writerow([
                datetime_str, o, h, l, c, v, qv, cnt, tbv, tbq,
                mpo, mpc, rate,
            ])
            n += 1
    os.replace(tmp, out_path)
    print(
        f'DONE {os.path.basename(out_path)}: {n} rows | '
        f'funding hits={funding_hits} | mark missing bars={mark_missing}',
        flush=True,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('-s', '--symbols', nargs='+', required=True,
                   help='Symbols to build, e.g. BTCUSDT ETHUSDT')
    p.add_argument('-base', default='data/futures/um',
                   help='Base futures/um directory (default: data/futures/um)')
    p.add_argument('-funding-dir', default='data/merged',
                   help='Directory with <SYMBOL>_funding_rate.csv (default: data/merged)')
    p.add_argument('-out-dir', default='data/backtest',
                   help='Output directory (default: data/backtest)')
    p.add_argument('-interval', default='1h', choices=['1m', '1h'],
                   help='Bar interval for the output CSV (default: 1h)')
    args = p.parse_args()

    for s in args.symbols:
        funding_file = os.path.join(args.funding_dir, f'{s}_funding_rate.csv')
        out_path = os.path.join(args.out_dir, f'{s}_{args.interval}.csv')
        build(s, args.base, funding_file, out_path, args.interval)


if __name__ == '__main__':
    main()
