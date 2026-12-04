"""Replay normalized snapshots from a local CSV; no network access."""
import argparse
import csv
import math
from itertools import groupby
from pathlib import Path

from engine import INITIAL, connect, load, update


FIELDS = {"ts", "pool", "mint", "name", "quote", "dex", "price", "liquidity",
          "created", "volume", "change", "buyers", "buys", "sells"}
NUMERIC = {"ts", "price", "liquidity", "created", "volume", "change",
           "buyers", "buys", "sells"}


def replay(path):
    with Path(path).open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if not FIELDS <= set(reader.fieldnames or []):
            raise ValueError("CSV is missing one or more required columns")
        rows = []
        for index, row in enumerate(reader, start=2):
            try:
                item = {k: float(row[k]) if k in NUMERIC else row[k].strip() for k in FIELDS}
                if not all(math.isfinite(item[k]) for k in NUMERIC):
                    raise ValueError("non-finite number")
                if any(item[k] < 0 for k in NUMERIC - {"change"}):
                    raise ValueError("negative input")
                if not all(item[k] for k in FIELDS - NUMERIC):
                    raise ValueError("empty identifier")
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError(f"invalid CSV row {index}: {exc}") from exc
            rows.append(item)
    if not rows:
        raise ValueError("CSV has no snapshots")

    db = connect(":memory:")
    try:
        for ts, group in groupby(sorted(rows, key=lambda p: p["ts"]), key=lambda p: p["ts"]):
            snapshots = {}
            for row in group:
                if row["pool"] in snapshots:
                    raise ValueError(f"duplicate pool at timestamp {ts}: {row['pool']}")
                snapshots[row["pool"]] = row
            update(db, snapshots, {}, ts)
        state = load(db)
        trades = db.execute("SELECT side, reason, pnl FROM trades ORDER BY rowid").fetchall()
        return state, trades
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path", type=Path)
    args = parser.parse_args()
    try:
        state, trades = replay(args.csv_path)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Error: {exc}\n")
    equity = state["equity"]
    realized = sum(pnl for _, _, pnl in trades if pnl is not None)
    print(f"თავისუფალი თანხა / Cash: ${state['cash']:.2f}")
    print(f"რეალიზებული შედეგი / Realized P&L: ${realized:+.2f}")
    if equity:
        print(f"ბოლო სრული შეფასება / Last complete equity: ${equity[1]:.2f}")
        print(f"მთლიანი შედეგი / Total P&L: ${equity[1] - INITIAL:+.2f}")
    if any(p.get("pending") for p in state["positions"].values()):
        print("ბოლო მონაცემები არასრულია / Final snapshots lack an executable quote.")
    print(f"გარიგებები / Trades: {len(trades)}")


if __name__ == "__main__":
    main()
