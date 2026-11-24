#!/usr/bin/env python3
"""
Batch-download monthly futures/um data for ALL USDT symbols.

Reuses the repository downloaders. Reads the symbol list from
data/um_usdt_symbols.json and processes a configurable index slice so large
downloads can be split into batches. skip_existing gives resume safety.

Examples:
    # 15m klines, symbols [0:100]
    python3 scripts/batch_download_um_usdt.py --type klines --start 0 --end 100
    # 15m mark price klines
    python3 scripts/batch_download_um_usdt.py --type markPriceKlines --start 0 --end 100
    # funding rate (monthly only, no interval)
    python3 scripts/batch_download_um_usdt.py --type fundingRate --start 0 --end 100
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "src"))

from binance_data_downloader.downloaders.kline_downloader import KlineDownloader
from binance_data_downloader.downloaders.mark_price_downloader import MarkPriceDownloader
from binance_data_downloader.downloaders.funding_rate_downloader import FundingRateDownloader
from binance_data_downloader.utils.logger_setup import setup_logger, log_level_from_string

SYMBOLS_FILE = os.path.join(PROJECT_ROOT, "data", "um_usdt_symbols.json")
CACHE_FILE = os.path.join(PROJECT_ROOT, "data", "symbol_dates.json")
DEFAULT_FOLDER = os.path.join(PROJECT_ROOT, "data")


def ensure_interval_cache_keys(interval: str = "15m"):
    """Ensure klines/markPriceKlines cache has the requested interval key so the
    downloader skips months before a symbol's listing instead of firing thousands
    of 404s. The cache stores a `_default` start date per (market, data_type,
    symbol); the downloader looks up by interval ('1m'/'15m'), which is normally
    absent. Works for any interval, not just 15m.
    """
    if not os.path.exists(CACHE_FILE):
        return 0
    with open(CACHE_FILE, encoding="utf-8") as f:
        cache = json.load(f)
    added = 0
    um = cache.get("um", {})
    for data_type in ("klines", "markPriceKlines"):
        for symbol, vals in um.get(data_type, {}).items():
            if isinstance(vals, dict) and "_default" in vals and interval not in vals:
                vals[interval] = vals["_default"]
                added += 1
    if added:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
    return added

DOWNLOADERS = {
    "klines": (KlineDownloader, True),
    "markPriceKlines": (MarkPriceDownloader, True),
    "fundingRate": (FundingRateDownloader, False),
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--type", required=True, choices=list(DOWNLOADERS))
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--end", type=int, default=None, help="exclusive, default=all")
    p.add_argument("--interval", default="15m", help="kline interval (klines/markPriceKlines)")
    p.add_argument("--years", nargs="+", type=int, default=None,
                   help="years, default 2020..current")
    p.add_argument("--folder", default=DEFAULT_FOLDER)
    p.add_argument("--log-level", default="INFO",
                   choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
    args = p.parse_args()

    setup_logger(name="binance_data_downloader",
                 level=log_level_from_string(args.log_level), log_file=None)
    logger = logging.getLogger("binance_data_downloader")

    added_keys = ensure_interval_cache_keys(args.interval)
    if added_keys:
        logger.info(f"为 {added_keys} 个符号补齐 {args.interval} 缓存起始日期（跳过上市前月份）")

    with open(SYMBOLS_FILE, encoding="utf-8") as f:
        symbols = json.load(f)
    end = args.end if args.end is not None else len(symbols)
    batch = symbols[args.start:end]
    if not batch:
        logger.warning(f"Empty slice [{args.start}:{end}]")
        return 0

    years = args.years or list(range(2020, datetime.now().year + 1))
    months = list(range(1, 13))
    cls, with_interval = DOWNLOADERS[args.type]
    downloader = cls(trading_type="um", max_workers=10)

    intervals = [args.interval] if with_interval else None
    logger.info(f"=== {args.type} | symbols [{args.start}:{end}] ({len(batch)}) | "
                f"years {years[0]}-{years[-1]} | interval={args.interval if with_interval else 'N/A'} ===")

    t0 = datetime.now()
    count = downloader.download_monthly(
        symbols=batch,
        intervals=intervals,
        years=[str(y) for y in years],
        months=months,
        folder=args.folder,
        download_checksum=False,
        verify_checksum=False,
        skip_existing=True,
    )
    elapsed = (datetime.now() - t0).total_seconds()
    logger.info(f"=== DONE {args.type} [{args.start}:{end}]: {count} files in {elapsed:.1f}s ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
