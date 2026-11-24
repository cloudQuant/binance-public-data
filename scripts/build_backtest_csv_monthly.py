#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Build backtest CSVs from MONTHLY 15m futures/um data for all USDT symbols.

Merges per symbol:
  - monthly 15m Klines      -> OHLCV + quote/count/taker columns
  - monthly 15m Mark Price  -> mark_price_open / mark_price_close
  - monthly Funding Rate    -> current_funding_rate on 00:00/08:00/16:00 UTC

Output: one 13-column CSV per symbol in data/backtest/, named <SYMBOL>_15m.csv:
  datetime, open, high, low, close, volume, quote_volume, count,
  taker_buy_volume, taker_buy_quote_volume,
  mark_price_open, mark_price_close, current_funding_rate

- Bar interval: 15 minutes; datetime format M/D/YYYY H:MM (UTC), e.g. 1/1/2020 0:00
- Mixed header/no-header source zips are handled (header lines stripped by
  checking whether the first field is a numeric timestamp).
- Funding rate is placed only on settlement bars (00/08/16 UTC, 15m aligned);
  all other bars get 0.
- Missing mark-price intervals (source gaps) are left blank; Kline bars are kept.

Examples:
    python3 scripts/build_backtest_csv_monthly.py --symbols BTCUSDT ETHUSDT
    python3 scripts/build_backtest_csv_monthly.py --all            # 905 symbols
    python3 scripts/build_backtest_csv_monthly.py --all --start 0 --end 100
"""

import argparse
import csv
import glob
import json
import os
import sys
import zipfile
from datetime import datetime, timezone

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYMBOLS_FILE = os.path.join(PROJECT_ROOT, "data", "um_usdt_symbols.json")
BASE = os.path.join(PROJECT_ROOT, "data", "futures", "um", "monthly")
OUT_DIR = os.path.join(PROJECT_ROOT, "data", "backtest")
INTERVAL = "15m"
BAR_MS = 15 * 60 * 1000

INTERVAL_MS = {"1m": 60 * 1000, "15m": 15 * 60 * 1000, "1h": 60 * 60 * 1000}

HEADER = [
    "datetime", "open", "high", "low", "close", "volume", "quote_volume",
    "count", "taker_buy_volume", "taker_buy_quote_volume",
    "mark_price_open", "mark_price_close", "current_funding_rate",
]
# raw kline column indices (12-col Binance layout)
IDX = {"open": 1, "high": 2, "low": 3, "close": 4, "volume": 5,
       "quote_volume": 7, "count": 8, "taker_buy_volume": 9,
       "taker_buy_quote_volume": 10}


def iter_rows(pattern):
    """Yield (timestamp_ms, fields) from all zips matching pattern."""
    for zip_path in sorted(glob.glob(pattern)):
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if not name.endswith(".csv"):
                    continue
                with zf.open(name) as fh:
                    for raw in fh:
                        line = raw.decode("utf-8").rstrip("\r\n")
                        if not line:
                            continue
                        first = line.split(",", 1)[0]
                        if not first.isdigit():
                            continue  # header line
                        yield int(first), line.split(",")


def load_klines(symbol):
    pattern = os.path.join(BASE, "klines", symbol, INTERVAL, "*.zip")
    out = {}
    for ts, c in iter_rows(pattern):
        if len(c) < 11:
            continue
        out[ts] = tuple(c[IDX[k]] for k in (
            "open", "high", "low", "close", "volume",
            "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume"))
    return out


def load_markprice(symbol):
    pattern = os.path.join(BASE, "markPriceKlines", symbol, INTERVAL, "*.zip")
    out = {}
    for ts, c in iter_rows(pattern):
        if len(c) < 5:
            continue
        out[ts] = (c[1], c[4])  # open, close
    return out


def load_funding(symbol):
    pattern = os.path.join(BASE, "fundingRate", symbol, "*.zip")
    out = {}
    for ts, c in iter_rows(pattern):
        if len(c) < 3:
            continue
        bar = ts // BAR_MS * BAR_MS  # align to 15m bar
        out[bar] = c[2]
    return out


def build(symbol):
    klines = load_klines(symbol)
    if not klines:
        return None
    marks = load_markprice(symbol)
    funding = load_funding(symbol)

    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, f"{symbol}_{INTERVAL}.csv")
    tmp = out + ".tmp"
    n = 0
    funding_hits = 0
    mark_missing = 0
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(HEADER)
        for ts in sorted(klines):
            o, h, l, c, v, qv, cnt, tbv, tbq = klines[ts]
            dt = datetime.fromtimestamp(ts / 1000, timezone.utc)
            dts = f"{dt.month}/{dt.day}/{dt.year} {dt.hour}:{dt.minute:02d}"
            if ts in marks:
                mpo, mpc = marks[ts]
            else:
                mpo, mpc = "", ""
                mark_missing += 1
            rate = funding.get(ts, "0")
            if ts in funding:
                funding_hits += 1
            w.writerow([dts, o, h, l, c, v, qv, cnt, tbv, tbq, mpo, mpc, rate])
            n += 1
    os.replace(tmp, out)
    size_mb = os.path.getsize(out) / 1024 / 1024
    print(f"DONE {symbol}: {n:,} rows | funding={funding_hits} | "
          f"mark_missing={mark_missing} | {size_mb:.1f}MB", flush=True)
    return {"symbol": symbol, "rows": n, "funding": funding_hits,
            "mark_missing": mark_missing, "size_mb": size_mb}


def main():
    global OUT_DIR, INTERVAL, BAR_MS
    p = argparse.ArgumentParser(description=__doc__)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--symbols", nargs="+", help="specific symbols")
    g.add_argument("--all", action="store_true", help="all USDT symbols from list")
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--end", type=int, default=None)
    p.add_argument("--interval", choices=list(INTERVAL_MS), default="15m",
                   help="kline interval (default 15m)")
    p.add_argument("--out-dir", default=None,
                   help="output dir (default data/backtest/<interval>/)")
    args = p.parse_args()

    INTERVAL = args.interval
    BAR_MS = INTERVAL_MS[args.interval]
    OUT_DIR = args.out_dir or os.path.join(PROJECT_ROOT, "data", "backtest", INTERVAL)
    os.makedirs(OUT_DIR, exist_ok=True)

    if args.all:
        with open(SYMBOLS_FILE, encoding="utf-8") as f:
            symbols = json.load(f)
        symbols = symbols[args.start:args.end]
    else:
        symbols = args.symbols

    print(f"=== 合并 {len(symbols)} 个币对 -> {OUT_DIR} ===", flush=True)
    results = []
    for i, s in enumerate(symbols, 1):
        try:
            r = build(s)
            if r:
                results.append(r)
        except Exception as e:
            print(f"ERROR {s}: {e}", flush=True)
        if i % 50 == 0:
            print(f"  progress {i}/{len(symbols)}", flush=True)

    total_rows = sum(r["rows"] for r in results)
    total_mb = sum(r["size_mb"] for r in results)
    print(f"=== ALL DONE: {len(results)} 文件, {total_rows:,} 行, {total_mb:.1f}MB ===", flush=True)


if __name__ == "__main__":
    main()
