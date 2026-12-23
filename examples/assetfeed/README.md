# AssetFeed mentions as a strategy series

[AssetFeed](https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=lse-terminal) counts posts about an asset
each day and publishes a sentiment index from 0 (very bearish) to 100 (very
bullish). This example saves both as a CSV and reads it from a strategy.

1. Get an AssetFeed API key and set it as `ASSETFEED_API_KEY`.
2. Run `python examples/assetfeed/fetch_assetfeed.py crypto bitcoin`
   (classes: crypto, stock, etf, forex, commodity). It writes
   `ASSETFEED_BITCOIN.csv`.
3. Import that file in the terminal. It is stored as `ASSETFEED_BITCOIN`.
4. Paste `strategy.py` into the editor, set `DATASET` if you chose another
   asset, and run it on daily candles.

One run brings the last 7 days (`--days` changes that), and the newest day can be two days old, so the
filter only touches the latest few bars at first. Older bars trade as a plain
crossover. Run the script again every few days and import the file again to
keep a longer history.

A day without a value stays empty in the CSV. The strategy does not treat it as
zero. It uses the mention counts; the sentiment column is there for your own
scripts. This is an example and not a trading signal.
