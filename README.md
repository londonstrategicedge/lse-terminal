# LSE Terminal

The IDE for systematic trading. Windows and Mac.
Download: https://londonstrategicedge.com/terminal

You write the strategy in Python. The terminal backtests it on the full
history, fits the models, and routes the orders. The model you talk to sees
the same screen you do and works the same engine: it reads the chart, runs
the backtest, edits the file, runs it again. The engine is a local Python
process. Connecting a hosted assistant sends it the conversation and the workspace context you choose to share.

## Toolbox

Choose **Create a tool** in chat or under **Toolbox → Tools**. Describe the
calculation you want and review the code before saving it. You can run the
tool again by name or pin a result to a dashboard.

For an example you can try straight away, open **Ready-made from LSE** and
add **Position size**. It runs on your computer.

![Running the Position size example in the Toolbox](docs/readme/toolbox.gif)

Save a workflow under **Skills** and type its name after `/` in chat.
For example, `/market-brief` prepares a brief for one instrument.

| Skills | Ready-made tools |
| --- | --- |
| ![Saved skills and their commands](docs/readme/skills.png) | ![Tools available to add](docs/readme/tools.png) |

## Workspace and charts

**Workspace.** A Python editor where your strategy lives. `strategy.py` is
the file the backtester and the live runner both use. Lookbacks are written
in days and the engine converts them to bars for whatever timeframe the
dataset has, so the same file works on hourly and daily data.

**Backtester.** Runs the strategy over the whole dataset. There is no bar
limit on local files. You can set a date range, run walk-forward folds or
Monte Carlo resamples, and add commission and slippage. You get the trade
list, the equity curve, drawdown, Sharpe, Sortino, VaR and time in market.

**Assistant.** DeepSeek V4.1 Flash and GLM 5.3 Flash use your Backtesting IDE balance
and hosted workspace. Open the model picker to connect your IDE account, add an
API key or link a self-hosted OpenAI-compatible model. Personal connections can
use the terminal's research tools and backtest included strategies locally.
Claude and ChatGPT agent subscriptions are also available in the picker.

**Models.** GARCH(1,1), Kalman filter, hidden Markov regimes, LSTM forecasts
and an autoencoder for anomaly detection. They fit on the dataset in view
and plot next to the chart.

**Data.** Over 500 TB. Tick and candle history across stocks, FX, crypto,
ETFs, commodities, futures, indices, rates and volatility; options chains
and options flow; economic series and release calendars; the US Treasury
curve; papers from NBER, BIS, the Fed and the ECB. Other sources come in
through the same adapter layer: a connected broker's prices can be charted
and traded, and a strategy can read any series as alternative data by its
name (`data["NAME"]`), from economic releases to your own imports.

**Execution.** Orders go through Brue Connect, the broker kit in this
repository's `brueconnect` folder
([its guide](https://github.com/londonstrategicedge/brue/blob/main/BRUE_CONNECT.md)).
Each broker has an adapter,
a small program on your computer. Your broker keys are kept on your
computer, handed only to that adapter and never sent to London Strategic
Edge. The terminal comes with the LSE demo account and adapters for the
brokers it supports. For any other broker, "+ Add your own broker" on the Connections
screen writes a starter adapter that you fill in with your broker's API
calls; the guide in the app takes you through it step by step. Positions,
fills and P&L show in the ticket and the assistant can read them.

**Dashboards.** Boards of widgets you write yourself. A widget is a few
lines of JavaScript that reads the terminal's data and draws it: candles,
prices, option chains, economic series, your own files. Each widget runs in
a sandbox that can read data and nothing else.

**Windows.** Any view opens in a window of its own, so the chart can sit on
one monitor and the workspace on another. The app remembers where each
window was and reopens it there.

**Pine Script.** In chat, ask for a drawing on the current chart or name an
instrument and interval. For example, ask “Mark yesterday’s high and low on
EUR/USD 15m” or “Box the last 20 completed candles and show the range in a
table.” The assistant writes an editable Pine indicator and applies it to the
chart. Open **Pine source** in the reply to inspect or edit it. Ask for a change
such as “Make that box teal” to revise the study.

**Open chart** returns to the saved instrument, interval
and studies. **Copy chart link** reopens that view in the same terminal
profile on this computer. The chart loads prices through your connected data
provider. You can also write or paste indicators in the Pine editor. Pine
Script is a trademark of TradingView, Inc.

## Market data keys

Open Markets for a Global Markets preview with recent candles and prices updating
up to twice per second. Guests can browse futures listings, but futures prices
require a key. Select a CME contract and add your LSE CME API key to chart it.
The key field and **How do I get a key?** guide appear
at the top of every page until you connect. A Global Markets key serves the data
in that plan. For paid CME Group or Nasdaq data, select the exchange listing or
add its key under **Connections → Exchange feeds**.
[Manage your LSE API keys](https://londonstrategicedge.com/data#api)

Connect Databento, Massive or a broker in **Connections**. Its instruments appear below the LSE markets in the sidebar. Open a source, choose a market and click a symbol to chart it. The chart shows the time of the latest price received. Rithmic opens the order book for the selected contract.

For historical downloads, open **Workspace → Import market data** and choose LSE,
Massive or Databento. The desktop app checks available historical products with
your provider and saves the selected records to your local data library. For
Databento, a $0 sample applies to the displayed schema and sample date. The app
checks the price for your exact request and asks before a paid transfer.
Each Massive or Databento import supports up to 10 million rows. Large archives
use temporary space on the drive containing My Data and can be previewed a page at a time.

Massive and Databento connections send the key directly from your computer to
the selected provider. Workspace imports keep keys in memory by default.
**Remember on this Windows account** saves an encrypted copy for that Windows
user. Disconnecting the provider removes its saved key.

## Install

Get the installer from https://londonstrategicedge.com/terminal. The app
checks for updates when it starts and every four hours, downloads them in
the background and installs them the next time it opens.

## From source

You need Python 3.10 or newer to run the engine. Use Node 22.12 or newer for the frontend and desktop builds.

```
git clone https://github.com/londonstrategicedge/lse-terminal.git
cd lse-terminal
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/lset
```

Brue Connect, the broker kit the terminal reaches every broker through, is
the `brueconnect` folder of this repository and ships in the terminal's own
package. If an earlier setup left a `brue-connect` folder next to this one,
remove it; if it installed `brue-connect` or `brue-language` into the same
environment, run `.venv/bin/pip uninstall brue-connect brue-language`, so
the Brue Connect in this repository is the one used.

`lset` starts the engine and opens the terminal in a browser tab.
To run the chart and engine tests, install the frontend dependencies and
generate the chart reference data first.

```sh
npm ci --prefix frontend
node tests/gen_ts_truth.mjs
.venv/bin/python -m pytest tests/
node --test tests/test_*.mjs tests/test_*.cjs
```

Set `BRUE_KIT_TESTS` to the tests directory of a Brue checkout to include
the broker adapter compatibility suite.

The installers are built with `desktop/build-mac.sh` and
`desktop/build-win.ps1`. `build-win.ps1` uses the Python given by `-Python`,
which must be 3.11.9 with this package (`pip install -e .`) and PyInstaller
installed. Install `desktop/windows-freeze-requirements.txt` into the build environment before running it.

## Files

`~/.config/lse-terminal/` has the key, imported data, workspace, indicators,
notebooks, dashboards and assistant chats.

## Licence

MIT.
