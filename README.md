# MemeHunter Paper Trader

An offline Python replay tool for experimenting with Solana launchpad strategies without risking real money. This extracts the paper-trading engine from MemeHunter v10 and feeds it timestamped snapshots from a local CSV. No wallet, API key, account, network access, or third-party packages required.

## Run it

With Python 3.9 or newer, from the repository root:

```sh
python replay.py examples/snapshots.csv
python -m unittest -v
```

On Windows, use `py` if `python` is not available. The included CSV is synthetic. The demo starts with $1,000 in virtual cash, opens one simulated position after three confirming snapshots, and closes it after a sharp price drop. The Georgian and English summary shows ending cash, realized P&L, last complete equity, and the trade count.

Provide your own CSV with the same headers. Use Unix seconds for `ts` and `created`, USD for `price`, `liquidity`, and `volume`, percentages for `change` (e.g. `5` means 5%), and transaction counts for `buys` and `sells`. Use one row per pool per timestamp. Liquidity, fees, and slippage are modeled estimates. Replay does not place orders and results do not predict live performance.

## ქართულად

MemeHunter-ის სიმულატორი CSV ფაილიდან კითხულობს ფასებსა და ბაზრის სხვა მონაცემებს და ვირტუალურ გარიგებებს ამუშავებს. ზემოთ მოცემული პირველი ბრძანებით გაუშვი ჩაშენებული მაგალითი, მეორე ბრძანებით კი ტესტები. საწყისი თანხა ვირტუალური $1,000-ია. მაგალითის მონაცემები გამოგონილია; რეალური ფული, საფულე, ინტერნეტი და API გასაღები არ გჭირდება.
