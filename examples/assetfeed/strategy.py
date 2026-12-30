# AssetFeed quiet-day filter
#
# An example, not a trading signal: a 9/21 EMA crossover that skips a buy when
# people posted about the asset far less than usual. Import the CSV written by
# fetch_assetfeed.py, then run this on daily candles of the same asset.
import pandas as pd

DATASET = "ASSETFEED_BITCOIN"  # the name of your imported file
QUIET_BELOW = 0.7              # quiet: under 70% of the usual count
MIN_EARLIER = 2                # earlier days needed to know what is usual
WINDOW_DAYS = 14               # how far back "usual" looks
LAG_DAYS = 2                   # a day's count can arrive two days later

saved = data[DATASET]
mentions = pd.Series(
    pd.to_numeric(saved["mentions"], errors="coerce").to_numpy(),
    index=pd.to_datetime(saved["ts"], unit="s").dt.normalize(),
).dropna()


def is_quiet(day):
    """False whenever there is not enough to judge the day."""
    if day not in mentions.index:
        return False
    # Weekends are compared with weekends only: many assets get far fewer
    # posts on Saturday and Sunday.
    weekend = mentions.index.dayofweek >= 5
    earlier = mentions[
        (mentions.index < day)
        & (mentions.index >= day - pd.Timedelta(days=WINDOW_DAYS))
        & (weekend == (day.dayofweek >= 5))
    ]
    if len(earlier) < MIN_EARLIER:
        return False
    return mentions[day] < QUIET_BELOW * earlier.median()


fast = df.close.ewm(span=int(params.get("fast", 9)), adjust=False).mean()
slow = df.close.ewm(span=int(params.get("slow", 21)), adjust=False).mean()
days = pd.to_datetime(df.ts, unit="s").dt.normalize()
known = days - pd.Timedelta(days=LAG_DAYS)  # the newest day a bar may look at

trades = []
entry = None
for i in range(2, len(df)):
    above = fast[i - 1] > slow[i - 1]
    crossed_up = above and fast[i - 2] <= slow[i - 2]
    if entry is None and crossed_up and not is_quiet(known[i]):
        entry = i
    elif entry is not None and not above:
        trades.append({"entry_i": entry, "exit_i": i, "dir": "long"})
        entry = None
if entry is not None:
    trades.append({"entry_i": entry, "exit_i": len(df) - 1, "dir": "long"})

plots = {"mentions, two days earlier": mentions.reindex(known).to_numpy()}
