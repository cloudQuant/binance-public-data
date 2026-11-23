#!/usr/bin/env python3
"""
Robustly merge Binance per-day/per-month ZIP files into a single CSV.

Handles mixed source formats where some zipped CSVs contain a header line
and others contain raw data only (Binance changed this over time). Every
data row is detected by a numeric 13-digit timestamp in the first column;
header lines are stripped. Rows are sorted by timestamp and de-duplicated,
and a single unified header is written.

Examples:
    python3 scripts/merge-zips-robust.py \
        -folder data/futures/um/daily/klines/BTCUSDT/1m \
        -out data/merged/BTCUSDT_1m_kline.csv -type kline

    python3 scripts/merge-zips-robust.py \
        -folder data/futures/um/monthly/fundingRate/BTCUSDT \
        -out data/merged/BTCUSDT_funding_rate.csv -type funding
"""

import argparse
import glob
import os
import zipfile

KLINE_HEADER = (
    "open_time,open,high,low,close,volume,close_time,quote_volume,"
    "count,taker_buy_volume,taker_buy_quote_volume,ignore"
)
FUNDING_HEADER = "calc_time,funding_interval_hours,last_funding_rate"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('-folder', required=True, help='Folder containing ZIP files')
    parser.add_argument('-out', required=True, help='Output CSV file path')
    parser.add_argument('-type', required=True, choices=['kline', 'funding'],
                        help='Data type (determines unified header)')
    args = parser.parse_args()

    header = KLINE_HEADER if args.type == 'kline' else FUNDING_HEADER

    if not os.path.isdir(args.folder):
        raise SystemExit(f"Folder not found: {args.folder}")

    zip_files = sorted(glob.glob(os.path.join(args.folder, '*.zip')))
    if not zip_files:
        raise SystemExit(f"No ZIP files in {args.folder}")

    # timestamp string -> raw data line (dict also de-duplicates)
    rows = {}
    skipped_header = 0
    for i, zip_path in enumerate(zip_files, 1):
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
                        if not first.isdigit():
                            skipped_header += 1
                            continue
                        rows[first] = line
        if i % 400 == 0:
            print(f"  read {i}/{len(zip_files)} zips, {len(rows)} rows", flush=True)

    ordered = sorted(rows.items(), key=lambda kv: int(kv[0]))

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    tmp = args.out + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='') as out:
        out.write(header + '\n')
        for _, line in ordered:
            out.write(line + '\n')
    os.replace(tmp, args.out)

    print(
        f"DONE {args.out}: {len(ordered)} data rows, "
        f"{skipped_header} header lines stripped, "
        f"{len(zip_files)} zips",
        flush=True,
    )


if __name__ == '__main__':
    main()
