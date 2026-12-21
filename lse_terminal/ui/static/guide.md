# TERMINAL WALKTHROUGH

Everything the terminal does, tab by tab, and how each part works. This is the same text the assistant reads when you ask it how the terminal works, so what it tells you and what you read here come from one document.

| Tab | What you do there | Needs the LSE key |
|---|---|---|
| MARKETS | Live charts with indicators and drawings, the option board, the news wall, the screener, the trade ticket and account dock | Global Markets has a live guest preview. Exchange feeds use their own paid keys. |
| BACKTEST | Write strategies in Python and run them on your own data, train machine learning models, replay bars and trade by hand | No |
| ECONOMIC | Release calendar with surprises, national statistics by country, bond yield curves, central bank board | Yes (NEWS: no) |
| WORKSPACE | The IDE with a real terminal, dashboards of widgets you code, a chart builder for any table, notebooks on an infinite canvas | No (a widget that reads LSE data: yes) |
| RESEARCH | New quant papers with an in app reader, interactive quant models fitted to your data | No |
| MY DATA | Import files, download databank history, manage the library, the ten samples | Only for the databank |
| TERMINAL WALKTHROUGH | This document: colour coded by area, searchable, cross linked, glossary at the end | No |

Search the walkthrough from the box above the contents; the glossary at the end defines every term the interface uses. Sections are colour coded by area (the dots above, the numbered badges, the left edge of each card); words in blue link to the section or glossary entry that explains them: hover for a preview, click to go there.

## What the terminal is

LSE Terminal is a free desktop application for market research and strategy testing. Charts, local backtests, machine learning and notebooks run on your computer. The AI rail sends requests to the model you select. Credit-backed backtests run in your hosted Backtesting IDE workspace.

Three things sit behind the app:

- **The engine.** A local Python server that starts with the app. It serves the interface, reads your imported files, runs your strategies, trains models and talks to data sources on your behalf. Every page in the terminal is a view over this engine.
- **LSE data.** Open Markets for a live Global Markets preview without entering a key. Connect a Global Markets key for the data in that plan. CME and Nasdaq exchange data have separate paid plans and keys.
- **The assistant.** A permanent right hand panel for credit-backed DeepSeek or GLM, personal API endpoints and signed-in agent CLIs.

The terminal is backtesting first. Charts exist to show markets and results; the centre of the product is writing a strategy in plain Python, running it on your own data, and reading honest numbers back.

## Getting started

Open **Markets** and choose a symbol. Global Markets loads recent candles and streams guest prices up to twice a second while the market moves. The header shows the time of the last price. While your Global Markets key is missing, the key field and blue **How do I get a key?** guide appear at the top of every main page. Paste the key and select **Enter**. Opening a CME or Nasdaq instrument shows how to connect that exchange. On a paid exchange listing, the preview names its Global Markets instrument when one is available. The CME folder opens on **Volume leaders**. Choose **All contracts** to browse other expiries. Nasdaq has its own folder.

Under **Connections → Exchange feeds**, each row shows the CME or Nasdaq access included with your saved key. If you have a separate paid key, add it on that exchange’s row. Open an instrument’s order book to see available depth. Level 1 shows the best bid and offer, Level 2 groups size by price, and Level 3 shows individual orders.

The ten sample datasets are ready to use as soon as the terminal opens.

1. **Open the app.** The engine starts in the background and the window shows MARKETS. The desktop app runs the engine on port 7799 (or the next free port); a source checkout run with `lset` uses 7787 and opens your browser. Either way the interface is `http://127.0.0.1:<port>/`.
2. **Connect a market.** For Global Markets, copy an active key or select **Issue key** in your LSE account. Paste it at the top of any main terminal page and select **Enter**. For CME or Nasdaq, choose the paid plan for that exchange, complete any required subscriber agreement in Billing, and copy the active key under **CME Group** or **Nasdaq**. Enter the exchange key when you open that market or select it under **Workspace → Import market data → LSE**. [LSE API keys](https://londonstrategicedge.com/data#api) · [CME plans](https://londonstrategicedge.com/pricing?venue=cme) · [Nasdaq plans](https://londonstrategicedge.com/pricing?venue=nasdaq)
3. **Look at MY DATA.** Ten sample datasets are already there in a Samples folder: GOLD, EURUSD, SPX500 and BTCUSD as hourly candles; SILVER, BRENT, USDJPY, NAS100 and AAPL as daily candles; USYIELDS, a daily US Treasury curve, as an alternative series. Every backtest and model in the app can run on these with no key and no import.
4. **Open BACKTEST.** Seven starter strategies are seeded into your workspace on first open. Pick one, click a dataset in the library on the left, press RUN, and the report prints in the terminal dock underneath.
5. **Ask the assistant.** Choose DeepSeek or GLM to use your LSE credits. For your own API key, open **Connections → AI providers** or use the assistant’s model menu. Choose DeepSeek, Z.AI (GLM), Kimi, Google Gemini, OpenAI, Anthropic (Claude), Microsoft Azure OpenAI, Groq, or OpenRouter. Azure also needs the resource endpoint and deployment name. **Test and connect** sends a short message to the selected model at the provider’s rates. You can retest a model under **Saved connections**. Claude and ChatGPT account sign-in are also available under **Agent accounts** in the model menu.

## The layout

The header holds the connection control, the five rail tabs, then TERMINAL WALKTHROUGH and MY DATA on the right, the update button, NEW WINDOW and the theme toggle; a secondary bar under the rail lists the active tab's sub views; the left column is the watchlist or the file library; the right rail is the assistant.

- **Connection control (top left).** Shows the active data connection ("Live data" or "No data key") and the connected broker. Click it to open the Connections screen (see Connections and keys).
- **Rail tabs.** MARKETS, BACKTEST, ECONOMIC, WORKSPACE, RESEARCH. Each tab is a page; the secondary bar under the rail carries its sub views (for example MARKETS has PRICE & CHARTS, OPTIONS, NEWS, SCREENER).
- **TERMINAL WALKTHROUGH and MY DATA (top right).** This document, and your imported files and library, each one click away from every page.
- **UPDATE.** Hidden until a newer release exists. It then shows the version, downloads it, and offers a restart to install. Source runs check hourly and show a banner instead.
- **NEW WINDOW.** Opens the view you are on in a window of its own, to put on another monitor (see More than one window, below).
- **Theme.** Choose Dark, Light, Midnight, Forest or High Contrast from the header. Use the arrow keys to preview, Enter to save and Escape to return to the saved theme. Your choice is remembered.
- **Left column.** On MARKETS it is the watchlist (live instruments in folders). On BACKTEST, MY DATA and WORKSPACE it is the library tree: your strategy files, your imported datasets and your notebooks in one list. ECONOMIC, RESEARCH and the walkthrough hide it. A chevron on the divider folds it to a slim strip.
- **Right rail.** The assistant, plus the trade ticket at the top when you are on MARKETS > PRICE & CHARTS with a live key. Drag its left edge to resize; the double chevron folds it. Drag the handle under the ticket up to make the ticket smaller and the assistant longer.
- **Window title.** Follows the charted instrument and timeframe on MARKETS, and names the page elsewhere.

### More than one window

The terminal can be spread over monitors: MARKETS on one, WORKSPACE on another, two charts side by side. Every window is the whole terminal on the same engine, with its own tab open.

- **Open one.** NEW WINDOW in the header opens the view you are on (Ctrl+Shift+N does the same). Ctrl-click, or middle-click, any rail tab or sub view to open that one. In the desktop app a new window goes to a monitor that has none of the terminal's windows yet and fills it; with one monitor it opens beside the window it came from.
- **Remembered.** The desktop app keeps each window's place, size and view, and brings them all back at the next launch. A window on a monitor that has been unplugged comes back on one that is connected.
- **Closing.** Closing the main window (the first one) closes the terminal and every window with it. Closing any other window closes only that one, and it is not brought back.
- **What the windows share.** One account, one engine and one set of your work: starred instruments, chart drawings and layouts, strategy files, notebooks, dashboards and chats are the same in every window, and a change saved in one is kept when another saves. One price allowance too: the watchlist's price calls are made once for all windows, so a second window costs your key nothing extra.
- **The assistant** is in every window. When it opens something for you ("open this file", "show the chart"), it does so in the window you last used.
- **In a browser** (the terminal run from source): NEW WINDOW opens a browser window; allow pop-ups for the page if the browser blocks it.

## MARKETS

MARKETS is live data: charts with indicators and drawings, an options board, a news wall, a screener across the whole instrument universe, and the trade ticket with its account dock. The symbol directory opens before sign-in. Live charts use your connected data source. Options, News and Screener open from the secondary bar.

### Price & charts

- **Symbol search and watchlist.** The box in the toolbar searches the whole LSE instrument list with suggestions as you type. Press Enter to chart the instrument whose symbol you typed, in upper or lower case, or the first suggestion when nothing matches exactly. The watchlist on the left lists every instrument in collapsible category folders with a logo, name, last price and spread; big folders load 200 rows at a time as you scroll. Clicking a row charts it and points the trade ticket at it. The star on a row (visible on hover) pins the instrument into a WATCHLIST group at the top of the sidebar, one list per data source, remembered with your workspace.
- **Connected sources.** Databento, Massive and connected brokers appear beneath the LSE folders. Open a source, choose its exchange in the Exchange box (the line beneath it says where its instruments trade, what they are and how many there are), then click a symbol. A Databento row shows the company's name and photo from the LSE catalogue beside the vendor's ticker, and the search box finds a US stock or fund by its ticker or by its company's name; a futures dataset is searched by product, for example ES. The source and time of the latest received price appear on a personal provider chart. Databento metered history is optional. You can receive live trades with historical downloads turned off. Rithmic contracts open the order book.
- **Timeframes.** From tick and 1 second up to 1 week on LSE data (tick, 1s, 30s, 1m, 5m, 15m, 30m, 1h, 4h, 1d, 1w). Imported files can only be viewed at their native resolution or coarser; finer buttons render disabled with the reason in the tooltip.
- **When candles do not load.** If a source cannot supply candles for an instrument, the chart area says so in the source's own words and offers Retry; the previous instrument's bars are cleared rather than left under the new name. While an instrument or timeframe is loading the chart area says so, with no bars of the one before. A source that holds fewer bars than a full page shows the bars it has. A connected broker that is still reading older bars is asked again twice, after about 8 and 25 seconds, and the chart fills in to the left; if you have moved or zoomed the chart by then, the older bars wait behind a Show button at the bottom left so the view does not jump.
- **Chart types.** Candles, Bars, Line, Area. (In this build Bars draws as candles.)
- **Indicators.** The Indicators button opens a searchable list of every registered indicator, about 115 shipped ones plus anything you write yourself. Click a row to add or remove it, star it to keep it at the top, and open the pencil on an active row to edit its parameters. Active indicators show as chips above the chart. Most indicator maths runs in Python inside the engine and comes back with the candles, so the chart and any script you write see the same values. The Pine Script indicators, the twelve that come with the terminal and any you write, are run by the chart itself on its own bars.
- **Custom indicators.** "+ Create custom indicator" at the foot of that list opens the indicator editor, which writes two kinds. "+ New indicator (Python)" is one Python file, `from lse_terminal import indicator`, one decorated function over the candle DataFrame. The draft previews live on the charted symbol while you type, overlay output draws on price, pane output draws below. "+ New indicator (Pine Script)" is a Pine Script you type or paste; the line under the editor says what it draws, and once saved and picked the chart runs it. The editor has examples (EMA cross, RSI, ATR bands), a Docs column with the full parameter and styles reference, and an Ask AI button that hands the code and the last error to the assistant. See Custom indicators.
- **Drawings.** The tool rail on the left of the chart carries 33 tools: trend lines and rays, parallel channel, arrows, horizontal and vertical lines, Fibonacci retracement and extension, sixteen shapes, brush, highlighter, freehand arrow, text, long and short position tools, and a measure tool. Drawings and indicator setups are stored per instrument and come back when you return to it. Escape cancels a drawing in progress; Escape or Backspace deletes the selected one. Star a tool to favourite it; lock, hide, delete selected and clear all sit in the same rail.
- **Screen layout.** The layout button offers grid presets from a single chart up to eight panes (2 and 3 horizontal or vertical, 2x2, 3x2, 2x3, 4x2) with sync toggles for symbol, interval, crosshair and time. With symbol sync off, a watchlist or search pick retargets only the selected pane.
- **Templates.** Save the current chart setup under a name (symbol, timeframe, chart type, active indicators with their parameters, and the appearance settings) and apply it later from the toolbar Templates menu or the chart's right click menu.
- **Chart layout panel.** Colours for candles, wicks, background, grid, crosshair, axis labels and the price tag; the chart's timezone (UTC, local, or ten named zones) and zoom speed. Edits repaint live and persist.
- **Right click on the chart.** Chart template submenu, Reset chart view, Flip chart, Remove drawings, Settings.
- **Live lines.** Bid and ask lines when a real quote exists, a bar close countdown on the price tag (blank when the market is closed), and your open positions on the charted symbol drawn as order lines you can select, drag the stop and target on, or close from the line.
- **Level 3 data.** A toolbar button that appears only when your key's plan carries order by order futures data and the charted instrument maps to a recorded contract. It opens a rail with an order stacking ladder and the order flow over a short delayed window. For most keys the button never exists.

### Options

The OPTIONS sub view is a full page option board over LSE data. The left rail lists every optionable underlying (most active first, ALL pinned on top) with a filter box. Two views: **Chain** shows calls and puts around the strike spine (Last, Vol, Prem, IV and Delta per side; Vega, Theta and Gamma with the Greeks toggle) for a chosen expiry, with a strikes shown control (Auto, 16, 30, 60, All) and a 15 second auto refresh; **Flow** is the stream of prints filtered by contract type and minimum premium ($10k to $1M), with new prints flashing and the large ones set heavier. The analytics column beside the chain carries put/call volume and premium, total premium, ATM IV, an IV smile, the ATM IV term structure, volume by strike, and the payoff at expiry of any contract you click. Without a key the page explains what it needs instead of erroring.

### News

The NEWS sub view is a headline wall behind an animated globe. Drag the globe to rotate, wheel or pinch to zoom, hover a pin to read its headline, click to focus, double click open ocean to reset. The right column has two blocks: LSE NEWSROOM, original articles that open in an in page reader, and HEADLINES, the wire. Both come from files shipped with the app, so the page works offline and needs no key. The same page is reachable from ECONOMIC > NEWS.

### Screener

The SCREENER sub view is the whole live universe as one sortable table, 100 rows per page with a running count. Asset class chips filter the rows; view buttons swap the columns: OVERVIEW (price, returns, volume, market cap, RSI, distance from the 52 week high, next event), PERFORMANCE (returns from 1 hour to 1 year, gap, move percentile), TECHNICALS (RSI, ATR, realised vol, Bollinger position, distance to the 20, 50 and 200 day averages, correlations and beta), FUNDAMENTALS (market cap, sector, P/E, dividend yield, margins, revenue and growth, earnings timing and surprise), OPTIONS (option volume, put/call, net premium, ATM IV, IV rank, skew, biggest print, max pain), POSITIONING (COT net positioning and change, insider buys and sells, news count) and EVENTS (next event, its impact, event risk score, macro surprise, average event move, days to earnings). Click a column header to sort (nulls last), type in the filter box to narrow by symbol or name, and click a row for the profile card: logo, description, sector, exchange, country, key stats and an Open chart button that jumps to PRICE & CHARTS. Refreshes every 30 seconds while open.

### Trading: the ticket and the account dock

- **Toolbox.** Open it from the assistant's header to manage skills and tools, share packs or add ready-made examples.
- **Trade ticket.** Sits at the top of the right rail on PRICE & CHARTS with a live key, or with a broker connected. It follows the charted instrument (logo, symbol, name), shows the account line (click it to change account in Connections), SELL at bid and BUY at ask with the spread between them, a size field in the venue's own unit (lots, shares or units), optional stop loss and take profit, and a margin block (one lot value, order value, tick value, margin, free margin after, used) computed from the venue's own terms. Open positions list inline with a one click close. The handle under the ticket makes it smaller, so the assistant has more room: drag it up and the ticket folds in steps (the margin block, then the account's list and search, then the account line, with SELL and BUY on one line); drag it down and they come back. Double click for the smallest ticket, or for the whole one. The instrument, SELL and BUY, the size, stop loss and take profit always stay.
- **Account dock.** The strip under the chart: Balance, Equity, Open P&L, Used and Free margin, Leverage in the account's currency, with Positions and History tabs. Left or right click a position row for Show on chart, Close 25%, Close half, Close 75%, Close position. The dock's top edge drags to resize and a minimiser folds it to the summary strip.
- **Asked for an order.** An assistant does not trade: it fills in the ticket as a card in the chat, and only your own press places it. See The Toolbox, **Order proposals**.
- **Where orders go.** With no broker connected, orders route to the LSE demo account (a paper broker with the same contract as a real one). Connect a broker in the Connections screen and the same ticket and dock drive that broker instead. See Connections and keys.
- **An answer that was lost.** BUY and SELL, and the chart menu's orders, wait while an order is out, so a second press does not place a second order. A broker can take an order, a close or a cancel and never answer it. The ticket then says it may have been carried out ("The order may have been placed: ... Check Positions before placing it again.") and offers **Ask again**, which asks the broker about that same request: the broker answers from its own record and never carries it out twice. Pressing the same order, close or cancel again asks again too. While it is held, any other order (at market or at a level), close or cancel on that connection for the same instrument is sent only after you say yes; one for another instrument goes without a question. If asking again about an order is answered that it is still not known, the ticket also offers **Place as new**: it asks first, because the broker may still carry out the first order, then places the same order again under a new client_id, and the first stays held, its warning on the line, until its own answer. The warning stays on the ticket's line, after any later answer, until the broker has answered about that request. After a reload the ticket opens on a connected broker with a request still out or held, and says it again: one whose answer has not come yet is shown as waiting for that broker's answer, with no **Ask again** (pressing it again asks first), and its answer is shown when it comes; one whose answer was lost is held again, with **Ask again**. A request held on another connected broker is named on the ticket's line with **Show**, which points the ticket at that broker. **Disconnect** asks first while anything is out or held on that broker; what is held is kept, and said again when you connect it.

## BACKTEST

BACKTEST is where strategies are written and tested on your own data. Three modes in the secondary bar: ALGO DEVELOPMENT (a code editor with one click backtests), MACHINE LEARNING (train models on your imports, on this machine), and MANUAL (bar replay you trade by hand). Entering the tab switches the data source to your library; nothing here touches live data.

### Algo Development

Choose **Create a tool** in a new chat or under **Toolbox → Tools**. Finish the request in your own words and send it when ready. For example, “Create a tool that compares the weekly returns of two stocks.” Review the proposed code and choose **Allow** to save it or **Deny** to decline. You can still ask the assistant to write a strategy or improve the open file in chat.

The library on the left is the explorer: your strategy files under WORKSPACE, your datasets under DATA, your notebooks under NOTEBOOKS. The editor is a syntax highlighted Python editor with tabs, a line gutter, and autosave 800 ms after you stop typing. Underneath is the terminal dock: an output console for runs, plus as many real shells and Python REPLs as you open (the + button; the chevron picks Shell or Python; the bin closes one). The chip beside RUN says which dataset a run will use.

**Running.** Click a dataset in the library to select it (its preview opens as a tab: columns and a 100 row sample with a Load more button). Press RUN. If the file looks like a strategy (it builds a `trades` list) it runs as a backtest on the selected dataset at that file's native timeframe, up to 100,000 bars; anything else runs as a plain Python script with its output streamed into the console and a STOP button.

**The report** prints into the console: every trade as a line (side, entry time and price, exit time and price, P&L and P&L %), a one line equity sparkline, then the statistics: net profit, final equity, trades with the win and loss split, win rate, profit factor, max drawdown (absolute and %), Sharpe, average trade, average win and loss, largest win and loss, longest winning and losing streaks, plus the extended block (VaR 95 and 99, CVaR, Sortino, Calmar, annualised return and volatility, exposure, average bars held). A green or red chip with the last result appears next to the file in the library. Anything the strategy puts in a `plots` dict draws as small chart panes above the console.

**Walk forward and Monte Carlo** run over the same engine and are reached through the assistant (its `run_walkforward` and `run_montecarlo` tools) or the engine's HTTP API. Walk forward sweeps a parameter grid on each training window and measures the untouched window after it, reporting per fold best parameters, in sample and out of sample profit and an efficiency ratio. Monte Carlo resamples the closed trade P&L a thousand times (seeded, so it is reproducible) for drawdown percentiles and risk of ruin. Neither has a button in the IDE in this build.

### The strategy contract

A strategy is a plain Python file. There is nothing to import from the terminal and no base class.

- `df` is already in scope: the selected candles as a pandas DataFrame with `ts`, `open`, `high`, `low`, `close`, `volume` (`ts` is epoch seconds).
- `params` is a dict of overrides, empty on a normal run. Read your tunables out of it, `fast = params.get("fast", 9)`, so walk forward can sweep them without editing the file.
- `data` is a lazy dict of every dataset in your library, keyed by exact symbol: `data["USYIELDS"]` or `data["NAS100"]` load on first read and cost nothing if unused. Join across datasets on `ts`, never by row position.
- Leave a list called `trades`, one dict per trade: `trades.append({"entry_i": 10, "exit_i": 25, "dir": "long"})`. Bar indexes or `entry_ts`/`exit_ts` in epoch seconds both work; `dir` defaults to long; prices default to those bars' opens (`entry`/`exit` override them); size defaults to the whole account, compounding (`qty` sets an absolute size).
- Optionally leave `plots`, a dict of name to per bar series, to draw panes above the console.
- The engine does sizing, commission, the equity curve and every statistic. Never hand roll those.
- A run is killed after 120 seconds by default.

Two comment lines at the top of a file pin it:

- `# run: EURUSD 1h` names the dataset (and optionally the timeframe) this strategy is meant to trade. RUN, the assistant's tools and the workspace runner all target the pinned dataset when no explicit one is given, so the same file reproduces the same numbers wherever it runs. Clicking a different dataset while a pinned file is open rewrites the pin visibly. A pin naming a dataset that is not in your library is a hard error, never a silent fallback.
- `# name: usdjpy_sma_trend` names the file when a chat code block is sent to the IDE.

Example:

```python
# run: EURUSD 1h
# name: ema_cross
import numpy as np
import pandas as pd

fast = params.get("fast", 9)
slow = params.get("slow", 21)
f = df.close.ewm(span=fast).mean()
s = df.close.ewm(span=slow).mean()
up = (f > s) & (f.shift() <= s.shift())
down = (f < s) & (f.shift() >= s.shift())

trades = []
entry = None
for i in range(len(df)):
    if entry is None and up.iloc[i]:
        entry = i
    elif entry is not None and down.iloc[i]:
        trades.append({"entry_i": entry, "exit_i": i, "dir": "long"})
        entry = None
```

Seven starter strategies are seeded into `workspace/strategies/` on first open (volatility targeted trend, Ornstein Uhlenbeck half life reversion, variance ratio gated trend, a yield curve regime overlay that reads the USYIELDS series through `data`, multi horizon time series momentum, Kalman slope trend, and a signal ensemble with an equity kill switch). They follow the house rules: decide on bar i, fill at bar i+1 open; causal rolling statistics only; parameters in `params` with defaults; horizons stated in days and converted from the dataset's own bar spacing.

### Machine Learning

Train models on your imported data with this computer's own CPU or GPU. The left column is a catalog of 21 models in six groups: FORECASTING (LSTM, ARIMA/SARIMA, Transformer, Prophet), CLASSIFICATION (XGBoost, Random Forest, LightGBM, CatBoost, MLP), RISK ANALYSIS (GARCH, Monte Carlo, Value at Risk, Copula, Regime Switching HMM, PCA factor analysis in 3D), DEEP LEARNING (CNN pattern recognition, Autoencoder anomaly detection, GAN price simulation), TIME SERIES (Wavelet decomposition, Kalman filter) and SENTIMENT (NLP). Each card carries a GPU tag when the model uses a GPU and a SETUP tag while its libraries are not yet installed. Selecting a SETUP model shows a banner that names the missing library, says whether it is on this computer yet and which other models use it, with an Install button; the download and install progress prints in plain words (what is downloading, how many MB), and the tag disappears when it finishes. The **Libraries** badge in the page header (installed count out of nine) opens the Libraries panel: every optional library on one row with its installed version, what was downloaded (size and date) when the terminal installed it, the models it unlocks, an Install button per row and Install all missing; the footer names the folder the installs live in (kept across app updates).

Every run is a small Python blueprint in the editor:

```python
from lse_terminal.ml import blueprint
run = blueprint.train(model="lstm_forecast", dataset="EURUSD",
                      timeframe="1h", bars=5000,
                      features=["close", "volume", "rsi_14"],
                      params={"epochs": 50, "sequence_length": 60})
blueprint.report(run)
```

Clicking a model writes its blueprint with the full parameter schema; the dataset dropdown rewrites the `dataset=` line in place so code and dropdown never disagree. **+ Build dataset** resamples an import to a timeframe and window (200 to 500,000 bars) and bakes in any of 69 features (volume, momentum, trend, volatility, statistical and economic families) as columns, saved to the ML dataset store. RUN streams the training log live; two trainings can run at once; STOP cancels. Results render as stat tiles from whatever the script reports (a PCA run gets an interactive 3D view with a scree chart), and RECENT RUNS lists the last twelve jobs to reopen. The header badge states the compute in use: GPU with the device name and memory, Apple Silicon, or CPU.

### Manual

Bar replay you trade by hand. The setup dialog asks for the pair, the timeframe (1 minute to 1 day; finer than the file's native resolution is disabled), the timezone, a start date and time (with quick ranges from last month to last year), optional starting capital (default 10,000) and an optional spread in pips (buys fill at ask, sells at bid). The chart then replays from that date one bar at a time: play and pause, speed (1x, 10x, 100x), step back and forward five bars, switch timeframe without losing your place, an Indicators button and a Layout popover for multi chart grids with crosshair sync. Trade with market buy and sell, buy and sell limits and stops placed on the chart, a lot size selector, and stop loss and take profit lines you drag on the chart (right click removes). Playback pauses while you place an order. Positions and pending orders list with live P&L. Trade History opens the full log; End opens the session report: win rate, profit factor, expectancy, max drawdown, Sharpe, streaks, trade duration, long versus short, sessions, an overall grade, and Export to CSV. Save stores the session (trades, pending orders, capital, position in the replay) on this machine.

## MY DATA

MY DATA is your library: files you import, files you download from the LSE databank, and the ten samples. Everything under BACKTEST, the WORKSPACE tools and the RESEARCH model fits read from here.

- **Import.** Click the drop zone or drop a file anywhere in the app: CSV, TSV, TXT, Parquet, Feather, Excel, JSON (up to 200 MB). Column names are matched loosely (ts, time, date; o/h/l/c or full words; epoch seconds or milliseconds or date strings). A file with open, high, low, close becomes **candles**, chartable and backtestable, with the timeframe inferred; any other timestamped numeric table becomes a **series**, an alternative dataset your strategies read through `data[...]`.
- **On disk.** Each import is stored as a normalised CSV (ts in epoch seconds) under `~/.config/lse-terminal/data/`, with a `manifest.json` beside them recording name, kind, rows, timeframe, folder, columns and date span. The page prints the exact path with an "open folder" link.
- **The library tree.** Shared by every page: WORKSPACE (your .py files) above DATA (imports) with folders you create, rename or delete (contents move up), drag and drop between folders, rename and delete on each row, and a tooltip with columns, rows, span and import date. Clicking a dataset from MY DATA takes it to Algo Development as the selected dataset with its preview open; in WORKSPACE the same click opens it in a tab beside your code (its columns, 100 rows a page, Download CSV, Copy code). In the Terminal's own Python (the WORKSPACE terminal in Python mode, RUN, the assistant's scripts) `pd.read_csv("AAPL_1M")` reads a dataset by its name, with or without `.csv`; a real file of that name where the code runs is read first.
- **Import market data.** Open the importer from Workspace or My Data. Choose LSE for Global Markets, CME, or Nasdaq, or choose Massive or Databento. If a source needs a key, connect it from the import window. Select an instrument, the available data type, and a date range. Candle and exchange feeds can also use exact UTC timestamps. The importer shows the selected feed’s allowance where available and adds the dataset after verification. A Databento charge requires approval of the displayed USD amount. If the quote rises, approve the new amount.
- **Import in Chat.** Ask the assistant for the data in your own words: “pull EUR/USD”, “get me a year of daily gold futures”, “download the last week of BTC ticks”. The assistant finds the instrument, downloads it into My Data and says what it saved. What you leave out it chooses and tells you: the instrument on your chart, 1h candles, the last 90 days (the latest day for ticks and trades, ten years for an economic series, the last 90 days and the next 30 for the economic calendar). While it downloads, its card in the chat says how far it is; a large download goes on after the assistant has answered, and the chat says when it has landed. A saved dataset's card stands open with its rows, dates and folder and an Open dataset button. Dates that reach back before your plan's history get what the plan has, and the assistant says so. A request that already names the provider, instrument, product, interval and dates starts at once without a model, for example “Import Databento XNAS.ITCH Level 3 for AAPL on 1 October 2026 from 14:30Z to 14:31Z into Downloads/AAPL.” A Databento charge still needs your approval of the quoted amount in the import window. The terminal reports the file under My Data. Open the dataset or download its CSV from the receipt.
- **Samples.** GOLD, EURUSD, SPX500, BTCUSD (1h), SILVER, BRENT, USDJPY, NAS100, AAPL (1d) and USYIELDS (a daily Treasury curve series) are seeded on first launch into a Samples folder. If you delete one, the RESEARCH model fit bar can add it back.
- **Preview.** Any dataset opens as a tab with its columns and a 100 row sample; Load more reveals up to 5,000 rows.

## ECONOMIC

ECONOMIC is the macro side: a release calendar with consensus and surprises, national statistics for every country the databank carries, government bond curves, and a central bank board. It needs the LSE key (NEWS does not).

- **CALENDAR.** Releases grouped by day: time, region, impact dot, event, Actual, Consensus, Previous (revised values marked). Filter by date range (Today, This Week, Next Week, Next Month, Past Month, Custom), by region (multi select with a Majors shortcut), by impact (All, High, Med, Low) and by text. Click a row for the detail pane: latest actual, consensus, the surprise (beat or miss), the next release and its expected value, and a history chart (bars, line or area; 1Y to All; consensus and previous overlays; beat and miss colouring). Speeches and auctions list but do not chart.
- **NEWS.** The same globe and headline wall as MARKETS > NEWS.
- **INDICATORS.** Every national statistic in the vault, by country and category: a country picker (sorted by depth of coverage), a category dropdown, and a table of series with source, latest value, one year change, frequency and observation count. Click a series for the pane: latest, change, range, and a line chart with 1Y, 5Y, 10Y and All ranges (percent series draw stepped).
- **BOND YIELDS.** Government curves back to 1990. Curve mode plots a country's whole curve today against one month and one year ago (with real yields where linked bonds exist) and tables each tenor with a one year sparkline, yield and 1D, 1M, 1Y changes in basis points. Cross country mode takes one tenor across every country. Click any row for that series' daily history.
- **CENTRAL BANKS.** One row per bank: policy rate, inflation, balance sheet, money supply and reserves, majors on top, with search. Click a row for the policy rate history, the next scheduled decision and the last six decisions, and the bank's other statistics.

## WORKSPACE

WORKSPACE is the full session: the IDE with an explorer, editor tabs and a real terminal; dashboards of widgets you code; a data visualisation builder for any table; and a notebook canvas. Entering it unfolds the assistant rail, since the point of the tab is code, data and the assistant side by side.

- **IDE.** The explorer is the same library tree (WORKSPACE files, DATA, NOTEBOOKS) with Import market data, Upload, Folder and Script buttons and the on disk path underneath (click to open the folder). Files open in tabs with dirty markers and autosave. New files are created inline (VS Code style), default to `.py`, and never overwrite. RUN runs the open file: a strategy as a backtest on the pinned dataset, anything else as a script. The terminal under the editor is a real PTY in your workspace folder: Shell (your system shell) or Python (the engine's own REPL, with the terminal's packages), with a restart button and a draggable sash. Files live at `~/.config/lse-terminal/workspace/`; allowed types are .py, .md, .txt, .json, .csv and .svg.
- **DASHBOARD.** Your own boards of widgets, each a few lines of JavaScript that reads the terminal's data and draws it (see Dashboard widgets, below).
- **DATA VISUALISATION.** Bring a table three ways: open a file (csv, tsv, txt, parquet, feather, xlsx, xls, json, ndjson; parsed in memory, nothing written), paste rows, or pick a library dataset. Then choose from twenty chart forms grouped Compare, Trend, Financial, Distribution, Relationship, Part of whole, Single value and 3D (bar, horizontal bar, grouped bar, line, area, candlestick, scatter, bubble, pie, donut, histogram, box plot, heatmap, radar, treemap, funnel, gauge, 3D bars, 3D scatter, 3D surface). Suggested forms for the loaded table are marked; hovering a tile previews it, clicking commits. The encoding bar assigns columns to X, Y or series (up to eight), size and colour; a palette picker persists; export as SVG or PNG (3D forms are PNG only: drag to rotate, wheel to zoom, double click to reset). A Columns card lists every field with its inferred type and a table view of the first 500 rows. Library rows with enough data show a MODEL button that jumps to RESEARCH > QUANT MODELS with the diffusion simulator fitted to that dataset.
- **NOTEBOOK.** An infinite canvas per notebook. Blocks: text, sticky note, code, maths (KaTeX), image, ink (pen and highlighter), shapes (line, arrow, rectangle, ellipse, triangle, diamond, star). Toolbar keys: V select, H hand, T text, N sticky, C code, M maths, P pen, G highlighter, E rubber, L A R O Y D S for the shapes, I image; a maths symbol palette with saved equations and handwriting recognition of drawn symbols into LaTeX; Paper sets the background colour and ruling (dots, grid, lines, plain); undo and redo (Ctrl+Z, Ctrl+Shift+Z); Fit everything (Ctrl+0). Images arrive by paste, drop or the picker. Each notebook is one JSON file under `~/.config/lse-terminal/notebooks/`, autosaved; images sit in its assets folder.

### Dashboard widgets

WORKSPACE > DASHBOARD is a board you build yourself. Each widget has a title, a size, a refresh period and its code. **Examples** adds a working one in a click (put/call ratio, price, quotes, yield curve, an economic series, options flow, the release calendar); **Add widget** opens the editor with a live preview on the right and the list of calls beside it. Drag a widget's title onto another to reorder, drag its corner to resize, **+ Board** for another board (double-click a board's name to rename it). Boards are saved on this computer and are the same in every window.

A widget's code is the body of an async function with three things in reach: `lse` (data), `ui` (drawing) and `el` (the widget's own element).

```js
// Put/call ratio by volume for one underlying
const chain = await lse.options.chain("SPY");
let calls = 0, puts = 0;
for (const c of chain) {
  if (c.contract_type === "put") puts += Number(c.volume_today) || 0;
  else calls += Number(c.volume_today) || 0;
}
ui.number(puts / calls, { label: "SPY put/call by volume", decimals: 2 });
ui.share([{ label: "Calls", value: calls, tone: "up" }, { label: "Puts", value: puts, tone: "down" }]);
```

| Data call | What it answers |
|---|---|
| `await lse.candles({ symbol, timeframe, limit, start, end, source })` | Bars, oldest first: `{t, open, high, low, close, volume}`, `t` in seconds. `source` is `"lse"` (the default) or `"mydata"` for an imported file |
| `await lse.prices([symbols])` | Latest `{symbol, price, bid, ask, ts}` for up to 50 symbols |
| `await lse.instruments(query, limit)` | Instruments matching a search |
| `await lse.chart()` | What this window's chart shows: `{symbol, timeframe, source}` |
| `await lse.options.underlyings()` | The underlyings with option data |
| `await lse.options.chain(underlying, { type, expiry })` | Every contract: `strike`, `expiry`, `contract_type`, `last_price`, `volume_today`, `premium_today`, `iv` and the Greeks |
| `await lse.options.flow({ underlying, type, min_premium, limit })` | Option trades, newest first |
| `await lse.macro.catalog({ dataset, country, search, limit })` | Economic series (`"economics"`) and bond yields (`"bonds"`) with their last value |
| `await lse.macro.series(symbol, { dataset, start, end, order, limit })` | One series: `{date, value}` |
| `await lse.calendar({ region, event, start, end, order, limit })` | Economic calendar releases |
| `await lse.screener({ where, sort, desc, limit })` | The screener's rows, filtered and sorted |
| `await lse.news()` | The news wire |
| `await lse.mydata.list()`, `await lse.mydata.rows(name)` | Your imported datasets, and one of them as rows |

| Drawing call | What it draws |
|---|---|
| `ui.number(value, { label, sub, decimals, prefix, suffix, tone })` | One figure; `tone` is `"up"` or `"down"` |
| `ui.line(data, { area, decimals, min, max })` | A line chart of bars, `[t, v]` pairs, `{t, v}` points or plain numbers; several lines as `[{ name, data }]` |
| `ui.bars(items, { horizontal, decimals, compact })` | Bars of `{label, value, tone}` |
| `ui.share([{ label, value, tone }])` | The parts of a whole on one bar |
| `ui.table(rows, { columns, limit })` | A table; a column is a key or `{key, label, align, decimals, format, tone}` |
| `ui.row(() => { ... })` | What is drawn inside sits side by side |
| `ui.text(words, { dim, small })`, `ui.canvas((ctx, width, height) => { ... })` | A line of words; a canvas to draw on by hand |

- **What a widget cannot do.** It runs in a sealed frame: it reads LSE data and your own files through the calls above and nothing else. It cannot place or change an order, read a key, read a connected broker's prices (a broker's terms can keep those with the chart and the ticket), or load anything from the internet.
- **Allowances.** Prices come from the terminal's one shared price call, so widgets add none. Every other call counts against your key like the page that shows the same data; a widget may ask 40 times a minute and a board 160, and a widget that asks more is told so in its own frame.
- **When a widget stops.** Its header says Stopped and the widget shows the error; Edit opens the code with the same error under the preview. Ctrl+Enter runs the code, Ctrl+S saves.
- **Ask the assistant.** It has this section: ask it for a widget and paste the code it gives into Add widget.
- **Pinned answers.** An answer from the chat kept on a board, refreshed by itself with no credits. See The Toolbox, **Pinned answers**.

## RESEARCH

RESEARCH is the reading tab: a live wire of new quantitative finance papers with an in app reader, and interactive visualisations of the standard quant models that you can fit to your own data. Articles need no key.

- **ARTICLES.** The newest papers from arXiv q-fin plus NBER, BIS, Federal Reserve and ECB working papers, refreshed server side (a shipped snapshot serves the page offline). The left column filters by LATEST, by source and by category (Options & Volatility, Portfolio & Factors, Microstructure & Trading, Risk, Machine Learning, Macro & Banking, Digital Assets, Methods & Computation); the search box matches title, abstract, authors, source and category. Each card carries the source, date, category, title, authors, abstract and a thumbnail of the paper's first page. Clicking a title in the desktop app opens the PDF inside the terminal (fetched by your machine, shown same origin), with Open in browser and an **Ask AI** button that hands the paper to the assistant with an instruction to read the full text first. Escape closes the reader.
- **QUANT MODELS.** Twenty interactive models with live parameters, grouped OPTIONS & VOLATILITY (implied vol surface, Black-Scholes, Greeks, Heston, GARCH(1,1)), SIMULATION & RISK (Monte Carlo GBM, diffusion simulator, Value at Risk, efficient frontier, correlation matrix, PCA factor structure, Nelson-Siegel term structure), FILTERS & STATE (Kalman filter, hidden Markov model, Gaussian process) and MACHINE LEARNING (neural network, XGBoost, LSTM, temporal ConvNet, transformer attention). Each shows its formula above the visualisation. The **FIT TO MY DATA** bar picks a library dataset (30 rows or more), a column when there are several, or several datasets for portfolio models; the options models can fit a live LSE option chain by underlying when a key is set. Toggle between the parametric view and your data, and read the provenance list (columns, sample, estimator, caveats) under the fitted chart. Fits run on your machine.

## The assistant

Choose a model in the right rail. Models under **LSE credits** use your LSE account balance. Personal model connections and agent subscriptions have their own billing.

### Models using LSE credits

Enter your Global Markets API key at the top of the terminal and choose a model under **LSE credits**. **Usage** shows the remaining balance and next reset for the account that issued the key. All of that account’s keys and the Backtesting IDE share those credits. Each completed turn reports its cost. To change or remove the key, open **Connections**.

Ask for a strategy in Chat. A file the assistant writes appears in the conversation and opens in the Workspace editor as it arrives. Blue lines with a plus sign show additions. Red lines with a minus sign show removals. Once the complete file saves on this computer, choose **Edit file** to work on it. A stopped reply leaves the partial source in Chat. If a local edit conflicts, **Save this revision as a copy** keeps both versions. **Attach file** lets you select a file from this computer or your workspace.

### Personal model connections

Open **Agent accounts** in the assistant’s model menu and choose a named adapter, or use **Usage** to manage connections. A named row opens its setup form or selects the saved connection. Chats through these connections use no LSE credits.

- **On your computer.** Start Ollama or LM Studio, load a chat model, then choose its row and select **Test and connect**. The terminal saves the connection after a complete test reply.
- **With a provider.** Choose your provider, enter your API key and select **Test and connect**. The terminal sends one short message and saves the connection when the model replies. Your provider’s API rates apply.
- **On your own server.** Choose **Connect your own API** at the bottom of the model menu. Enter a connection name, an OpenAI-compatible API base URL and the model ID. Add a key if your server requires one.
- **Thinking effort.** The selector beside the composer offers Provider default, Minimal, Low, Medium, High, Extra high and Max when the selected model supports a reasoning control. The engine translates the choice to that provider's native API parameter. Models with fewer levels map adjacent choices to their closest supported level; the selector's tooltip explains the mapping. Provider default omits the effort parameter and preserves the model's own default. Models and endpoints without a verified control do not show the selector.

The terminal selects your connection for the next message. With terminal tools enabled, BYOK models use the same local Terminal capabilities as the LSE-credit assistant: market and account data, LSE Data through the key held by this Terminal, workspace listing and file reads/writes, strategy backtests, walk-forward and Monte Carlo tests, ML workflows, research, web tools, skills and Toolbox actions. They can inspect MY DATA datasets with list_datasets and get_candles, and use run_python for pandas/numpy analysis of the local CSV files under LSE_TERMINAL_DATA_DIR; Python starts in the strategy workspace. LSE-credit inference still uses LSE credits; BYOK inference is billed by your selected provider and does not consume LSE credits. Workspace writes and local code execution require an Allow/Deny approval in the Terminal, and broker-data restrictions still apply. Switch tools off for a chat-only endpoint. The desktop stores this connection locally and sends the key only to its endpoint. To remove it, select the model, open **Usage** and choose **Manage**.

- **Thinking effort.** The selector beside the composer offers Provider default and a normalized Minimal-to-Max scale. BYOK maps each choice to the selected model’s native Chat Completions parameters: OpenAI/Azure map Minimal to low and Max to xhigh on GPT-5/6; older o-series models stop at high. Claude uses adaptive effort on newer models and bounded thinking budgets on older ones. Gemini 3 Pro exposes low/high, while Flash also supports none/medium. DeepSeek can disable thinking at Minimal and uses low/high/max when enabled. GLM-5.3 always reasons and accepts low/high/max; GLM-5.2 has a thinking toggle and the same effort tiers. Kimi K3 exposes low/high/max, while K2.x models may only offer Instant versus Thinking. OpenRouter uses `reasoning.effort`; Groq exposes model-specific options (including Qwen 3.8 and GPT-OSS). Where a model offers fewer native tiers, the selector maps adjacent choices to the nearest supported level. Provider default sends no override. LM Studio and Ollama keep their defaults here because their documented reasoning controls use different API routes than this Terminal’s Chat Completions adapter. Higher effort can increase response time and provider-billed output-token usage.

### Your own agent

- **Providers.** Claude (Anthropic's Claude Code CLI) and ChatGPT (OpenAI's Codex CLI). Pick one in the provider menu at the top of the rail; the row shows its status (Not installed, Sign in, the account email, Ready). These CLIs use your own account and subscription.
- **Install and sign in.** If the CLI is missing, an Install button runs its npm install with the output streaming into the panel. Log in runs the CLI's own login: the browser link (and a paste the code field when the CLI asks) appears in a card, and success posts your signed in identity. Account & usage in the `/` menu shows the identity, connection mode (subscription, API key or Foundry), sign out, and remove connection.
- **Models.** The model button at the top of the rail, and Switch model in the `/` menu, list the models your own CLI offers for your account, in its own words. The terminal asks the CLI each time the menu opens, so a model your provider releases appears there without an app update, and one it withdraws leaves. A CLI lists only the models it knows, so when a newer version of the CLI is out the menu offers it as one row, "Update Codex to …" or "Update Claude Code to …": one click (or `/update`) runs the CLI's own updater, a few seconds, and the menu then lists the new models. The terminal also keeps the CLI up to date by itself unless you turn that off: when a newer release is out it runs the CLI's own updater, never while it is answering you, and tells you in the chat each time it has; `/autoupdate off` stops that and `/autoupdate on` turns it back on. An update the CLI's own updater cannot make (a CLI that winget, Homebrew or your administrator manages) is not tried again for that version. A model that needs a newer CLI is shown dimmed with the version it needs. Custom model… takes any model name the CLI accepts, and `/model default` returns to the CLI's own choice.
- **What it is told.** On the first turn the agent receives a brief: what the app is, where your data lives, the strategy contract, the pin lines, the tools, this walkthrough, and anything you wrote in USER.md. The brief is also written to `~/.config/lse-terminal/ai-workspace/` as `LSE-TERMINAL.md`, `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, `QWEN.md` (one text under every name the CLIs read) beside `GUIDE.md`, `context.json` (the live app state, refreshed every turn), `strategy.py` (a mirror of your open editor) and `backtest.py` (a runner the agent can call).
- **USER.md.** The one hand editable instruction file, opened from the gear in the rail. Trading style, preferred markets, risk rules, tone: everything you write there is appended to what every agent is told.
- **Its tools.** The terminal exposes its own capabilities to the agent as native tools: run_backtest, run_walkforward, run_montecarlo, get_candles, list_datasets, get_positions, get_fills, get_economics (the macro calendar for event studies), import_lse_data (downloads history into your library when you ask for data, choosing what you left out), list_research and read_research_paper, read_guide, list_ml_models, build_ml_dataset, generate_ml_blueprint, run_ml_blueprint, get_ml_job, open_in_app (opens a dataset, a file, or a page on your screen), list_workspace, read_workspace_file, write_workspace_file, run_python (runs a script in the workspace), web_search, fetch_url, browse, remember and recall. The tool strip under the chat header lists them; click one for its parameters. The same tools are served on `http://127.0.0.1:<port>/mcp` for any other MCP client on your machine (a Claude Code session in an editor, Claude Desktop).
- **Autonomy.** Ask (every risky action needs your Allow in the chat), Auto edit (file edits run, commands still ask), Full auto (no prompts; confirmed once). Allow, Always allow and Deny cards appear in the transcript; Always allow persists a rule.
- **Seeing your screen.** In the desktop app a screenshot of the window is taken before every turn and its path is given to the agent, with the instruction to use it for shape (what is charted, which panel is open) and never for numbers, which come from context.json or a tool.
- **Safety nets.** Every turn snapshots your workspace first; the message shows a Revert button that restores the files. Sessions resume where they left off; Previous chats reopens any conversation. `remember` stores durable facts about you (`~/.config/lse-terminal/assistant_memory.json`) that are handed to the agent at the start of every chat.
- **Modes.** Eight stances the assistant can take, for managed models and your own agent: `/quant` (practitioner rigour: causality, costs, benchmark, sample size), `/audit` (adversarial review of the code on screen: leaks, bugs, overfitting, with a SAFE / FIX FIRST / DO NOT TRUST verdict), `/teach` (explain concept and code line by line), `/fast` (answer only), `/research` (hypothesis first: literature, mechanism, testable design), `/risk` (sizing, drawdown, ruin, correlation), `/debug` (read the error, root cause, smallest fix, verify), `/pm` (a six line portfolio manager brief: decision, size, invalidation). `/quant` alone sets the stance for every turn until `/mode off`; `/quant <text>` runs one turn in it. The composer names the active mode, user bubbles carry a small mode tag, and the mode persists with the chat.
- **Chat chrome.** The `/` menu holds Attach file, Mention a dataset, Clear conversation, Mode, Switch model, Effort (Claude), Account & usage, Usage today, Switch account, Open the agent's terminal, Help, and under their own headings your **Skills** and your **Tools** (see The Toolbox). Paste an image into the composer and the agent receives it. Stop aborts a turn.

### LSE Data in the chat

Every assistant reads London Strategic Edge's data directly with your LSE key: prices and ticks, company profiles and financial reports, earnings, insider trades, the economic calendar and economic series, bond yields, option chains and option flow, and Commitments of Traders. Ask in plain words ("what did Apple earn in the last four quarters", "where is the German ten-year", "what is on the US calendar tomorrow"). Its card in the chat says **LSE Data** and what was read. What your plan allows is what it can read; a refusal says why. It reads figures for the answer and saves nothing: to keep history in MY DATA, ask it to download.

### Ask AI buttons

The indicator editor and the research reader carry Ask AI buttons that unfold the rail and prefill the composer with the code (and its last error) or the paper; WORKSPACE unfolds the rail on entry.

## The Toolbox

The Toolbox holds everything you add to your own Terminal as a skill or tool. Open it with the **Toolbox** button in the assistant's header, beside **New chat**. **Skills** stores instructions you can reuse. **Tools** stores calculations you can run by name.

Choose **Run** beside a skill or tool to use it. On a narrow screen, open **⋯** for **Edit**, **Export** and **Delete**. **Undo** is available briefly after deletion. Press Escape to go back a step or close Toolbox.

### Skills

A skill is a playbook you save once and run again by name: which data to read, what to work out, and the shape of the answer. Every assistant in the rail can run one.

- **Run one.** Type `/` in the chat and choose a skill under **Skills**, or type its name, or press **Run** on its row in the Toolbox. Add what to run it on after the name: `/market-brief EUR/USD`, `/earnings-preview NVDA`. `/skills` lists them.
- **Make one.** Do the work once in the chat, then ask the assistant to save it as a skill, or choose **Save this chat as a skill** in the `/` menu. The assistant writes the steps and tells you the name. You can also ask outright: "make a skill that compares two stocks over a year", or press **New skill** in the Toolbox's **Skills** tab and say in a line what it should do.
- **Read or change one.** Each skill is a text file in WORKSPACE, under `skills/<name>/SKILL.md`. Open it and edit the steps like any file. `/skills delete name` removes one; so does deleting its file.
- **Three to start with.** `/market-brief` (where an instrument is, what moved it, what is due), `/earnings-preview` (a company before it reports) and `/backtest-idea` (an idea in words to a tested strategy).
- **Who may change one.** Claude and ChatGPT ask before writing a skill, as for any file, unless you chose Auto edit or Full auto. A model on LSE credits or a personal connection can save a new skill, and the chat says so, but cannot replace one you already have.

### Tools

A tool is a reusable calculation you or your agent can run by name. Choose **Create a tool** to describe it in chat. After you send the request, review the proposed code before you allow it to be saved. For a local file you can edit yourself, choose **Start from a template**. Give it a name and choose **Open in Workspace**. The example uses an LSE key to read market data.

Under **Toolbox → Tools**, choose **Run** to enter values and see the result. Running a tool directly uses no model credits. **Edit** opens its file in Workspace. **Delete** shows affected pins before you confirm, and **Undo** restores the file. In chat, type / to see your tools. Choose one to run it with its default values or type a command such as `/movers days=10` to change them. Each run has a 90-second limit. Errors show the line and reason.

### Answers kept by name

Any assistant can keep a table it reads by name instead of reading all of it: ask it to "keep a year of SPY daily candles as spy_year". The table goes into your library under **Kept answers**, where WORKSPACE opens it as a table; the assistant is told only its size, its columns and its first rows (with `into`), and code reads it back by name: `pd.read_csv("spy_year")`, or `terminal.table("spy_year")` inside a tool. The assistant's kept answers gather in MY DATA under **Kept answers**. To clear them, press the ✕ on that folder (or right click it, **Clear kept answers**), or **Clear them** on the line under the Tools tab's list; both ask once, and only the answers the assistant kept go, never a dataset of yours.

### Pinned answers

Keep an answer's table or chart on your dashboard. It refreshes itself and costs no credits. When the assistant reads figures with a data tool (LSE Data, one of your saved tools, candles, the economic calendar, your positions or fills), press **Pin to dashboard** under its card in the chat (it stands under the card whether the card is open or not): a small box asks the title, the board when you have more than one, how often it refreshes (when the board opens, every minute, every 5 minutes, every hour) and, for a series over time, a table or a line chart. Press **Pin** and the button says **Pinned · Open dashboard**, which shows the board with the new widget lit. You can also ask in plain words ("pin Apple's last 30 daily closes to my dashboard", "what's on my dashboard?"); the chat shows **Allow** and **Deny** before anything is pinned.

- **What it keeps.** The question, not the rows: the tool and what it was asked. Each refresh asks the same tool again, with no model. A question that reaches up to today moves forward with the calendar, so "the last 30 days" stays the last 30 days and "today's calendar" is today's.
- **On the board.** A pin is a widget like the others: drag it, resize it, move it between boards. Its header shows when it last refreshed, **↻** to refresh now, and **⋯** to rename it, change how often it refreshes, show it as a table or a line chart (and which column the line follows), or remove it (asked once, with **Undo** for a moment after).
- **When a refresh fails.** The last good rows stay, the header says Not refreshed, and one line under it says why in the tool's own words.
- **What can be pinned.** Answers of tools that only read. A tool that changes something is never pinned, and a broker's prices stay with the chart and the ticket.

### Order proposals

Ask any assistant in the rail for an order in plain words ("buy 2 lots of EUR/USD with a stop at 1.0850") and it does not trade: it fills in the ticket for you, as a card in the chat. The card reads like the ticket: BUY or SELL, the size in the account's own unit, the instrument, Market or the limit or stop level, stop loss and take profit, the account by name, and LIVE in words when the account is not a demo. The order is checked first as the ticket's account would take it, so a size below the instrument's smallest, an instrument the account does not list or a limit on an account that takes orders at market only is refused in a sentence instead. **Place order** places it through the ticket, as BUY or SELL there would, and the card then says what the broker answered: the fill, the working order, or the broker's own reason. **Review in ticket** fills in the ticket instead, so you can change anything there before you place it; a limit or a stop waits on a line of its own under the size, with its price and its own Place button. **Dismiss** closes it. Only your own press places an order. A card stays open for ten minutes; after that, after the Terminal restarts, or once the ticket is on another account, it has lapsed and offers **Propose again**, which puts the order back in the chat box.

### Packs and the shelf

Choose **Export…** in the Toolbox to share skills, tools, pinned answers or boards in a `.lsepack` file. Select the items, name the pack and choose **Export**. A board includes its pins. Exporting a pin from its row also includes its saved tool. Check code and notes for private information before sharing them.

Choose **Import a file** or drop a pack on the Toolbox. Review its contents before choosing **Add**. Use **Show all** to read the complete code. If a name is taken, choose **Replace**, **Keep both** or **Skip**. Pins follow the renamed tool when you keep both copies. Unsupported items in older packs are skipped. Importing a pack runs no code. Review the warning for each tool before adding it.

> This is a program. It runs on your computer, on LSE data and your workspace's files only: it cannot use the internet or read your keys. Read it, or only add packs from people you trust.

Open **Ready-made from LSE** to browse examples. Choose **See inside** to review one or **Add** to save it. **Position size** (`/position_size`) calculates units from your account risk, entry and stop. **Gap scan** (`/gap_scan`) compares opening prices with the previous close. **Correlation table** (`/correlation`) compares daily returns. Run **Morning brief** (`/morning_brief`) when you want a summary of the US ten-year yield, releases and your watchlist. **Markets at a glance** adds a dashboard with yields, calendar events and watchlist prices. Market data requires an LSE key.

## Connections and keys

Select **London Strategic Edge** at the top left to open **Connections**. Here you can manage LSE keys, data providers and brokers independently.

- **DATA CONNECTION.** Use **Add key** or **Change key** for the main LSE connection. Under **Exchange feeds**, each exchange shows the levels your plan includes. You can add or change a separate exchange key there.
- **BROKERS.** One row per venue. First the brokers this terminal ships an adapter for, such as Alpaca, each a row of its own with its key boxes; then any London Strategic Edge lists; then the ones you linked yourself; then "+ Add your own broker". A listed venue this build cannot run yet says "update to use". Click a row to open it; the connected one is open already.
- **Keys.** A broker that needs keys shows its key boxes as soon as you open its row. For a listed venue the fields come from its listing; for a broker you linked they come from the adapter's own handshake. What you type stays in the boxes while the screen refreshes itself; it is held in memory only, and is dropped when you press Connect, close the row or the screen, or unlink the broker. If a box a listing marks required is empty, Connect says which and sends nothing; if a broker you linked refuses, the card shows its own message and names the boxes you left empty. What you type is stored by the engine in that broker's private folder on this machine and handed to the adapter as environment variables when it starts. It rides no protocol message and is never sent to London Strategic Edge. Once keys are saved the card says which fields are saved (never their values) and Connect uses them without asking again. Change opens the form; a box left empty keeps the saved value; Forget keys deletes them, and it is the only thing that does.
- **Connecting.** Connect opens the session. A broker with its own login page opens it in your browser and waits (up to five minutes); a login that reaches several accounts lists them all, marks each LIVE or DEMO, and takes two clicks to choose one. If a connect fails, the reason is shown on the card in the broker's own words, whole, and Connect can be pressed again; for a broker you linked, the last lines its adapter printed are shown under it. A broker linked from a row we list keeps that row's note on making its key beside its boxes (OANDA's note also says who may not use its API). While a broker you linked is connected, and after it disconnects or stops, its card keeps the lines its adapter printed under "Lines the adapter printed". For a broker whose prices stay on this computer, that card is where they are kept: the terminal's own log gets a line saying so instead (only what a file of your own prints before it first answers the terminal, which has not yet said its terms, goes to the log).
- **Real money.** A broker whose mode is anything but paper asks before it can trade. It asks when you press Connect: "Allow trading" or "Connect read-only". A login that reaches several accounts, none chosen yet, is not asked then, because whether it is live belongs to the account. Once you choose one, its card says whether that account is live and offers Allow trading; a login that turns out to reach one account asks as soon as it has connected. So does one that was paper when it last connected (a file of your own you have just set to live, say): it asks as soon as it has connected, and stays read-only until you answer: "Allow trading" or "Stay read-only". While that question is up, the card behind it already shows the connection as it is: connected, read-only. Read-only shows the account, positions and prices, and the engine refuses every order; the card says so and offers Allow trading, and the top left line reads "(LIVE, read-only)". Allowing lasts for that connection only: disconnect and connect again, and you are asked again. Paper brokers never ask.
- **A broker's terms.** Some brokers license their prices to you alone, and some have you place every order on a live account yourself. Such a broker's row says so in one line under its name, with "Read the terms" for its own page, and the Allow trading question repeats it. When a broker's prices are yours alone, the chart, the ticket, the positions and your own strategies use them on this computer as usual, and nothing sends them on: the assistant is told the balance, the sizes and the entry prices, but not the prices or the figures worked from them (open P/L, equity, margin), no screenshot of the window is taken for it while those prices are on screen, and its tools and any code it runs get a sentence saying why instead of the prices. When every order is placed by you, the ticket, the dock and the chart work as usual on the live account, and an order the assistant or any other program sends is refused with the reason. On a paper account the assistant can still trade. Terms we list for a broker hold from before its first connect; when the broker and our listing both state terms, the stricter of the two applies.
- **Use and Disconnect.** Select Use to trade with the connected broker. For a broker that provides candles, open its folder below the LSE markets and choose an instrument to see its chart. The other connected sources stay in the sidebar. Disconnect returns the ticket to the demo account.
- **Ask to be listed.** "Are you a broker? Ask to be listed", at the foot of the screen, opens the broker inquiry form (firm, website, contact, work email, asset classes, regulator, message) for firms that want to be listed. It posts to London Strategic Edge, not to your engine.

### Add your own broker

For a broker the terminal does not ship, add an adapter: a small Python program on this computer that talks to your broker's API. Your keys are kept on this computer and handed only to that program. You need Python 3.10 or newer, and your broker's API keys and its API documentation.

1. **Get the starter adapter.** Open the Connections screen with the control at the top left (it names your data source and has a small arrow), press "+ Add your own broker", then "Create my starter adapter". It puts `my_broker_adapter.py` in a folder of your own, `LSE Terminal/brokers` in your home folder, and fills in its path in step 2 for you; "Open folder" shows it. A file already there is yours and is kept as it is. In a browser, "or download it" saves the file instead, and your browser's downloads list shows where ("Show in folder", or "Show in Finder" on a Mac).
2. **Try it as it is.** In the same card, under "Add it to the terminal", give it a broker name (it becomes the broker's ID on this computer, such as `acme-markets`). The file's path is filled in if step 1 created it; otherwise paste its full path (on Windows: right-click it, "Copy as path"). Press Test and add. The starter needs nothing under "More options". The terminal runs the file once before it adds anything; if that fails, nothing is added and the card shows the file's own error and the last lines it printed. The new row asks for an API key and an API secret: type anything in both, press Connect, then Use. The chart shows its instruments and the ticket and the account dock trade on it, on practice prices made inside the file: the instruments are made up, and nothing leaves your computer.
3. **Make it yours.** Open the file in a text editor. Every line that begins `# YOUR BROKER:` marks a place where your broker's API call goes. If your broker needs other key boxes than an API key and an API secret (a username and a password, say), change `credential_form` and the names `broker_login` takes to match. What is typed in a box reaches the file as `BRUE_CRED_` and the box's key in capitals: `api_key` is `BRUE_CRED_API_KEY`, and a box with the key `username` is `BRUE_CRED_USERNAME`. Keep `mode = "paper"` while it trades a demo account. For real money set `mode = "live"`: the terminal then asks you when it connects, and sends it no order until you press Allow trading, on each new connection.
4. **Test it.** Open "For developers: test your adapter on this computer" at the foot of the card: it shows the command for this computer and how to run it in the folder where the file is. It tests the file named `my_broker_adapter.py` there: if your browser saved it under another name, such as `my_broker_adapter (1).py`, rename it first; if you gave it a name of your own, put that name in its place in the command (a name with no spaces is simplest). It runs the broker kit's test of an adapter, which places and closes orders, so run it only on practice prices or a demo account; it does not test a file whose mode is not paper. It hands the file `practice` as its key and secret, as `BRUE_CRED_API_KEY` and `BRUE_CRED_API_SECRET`: if you changed the key boxes, change those names in the command to match (step 3): `BRUE_CRED_USERNAME` and `BRUE_CRED_PASSWORD` for a username and a password. Once the file calls your broker, put your demo key and secret there instead, and only demo ones, because the window keeps a record of what was typed in it. It has passed when its last line says `0 fail`; a line marked SKIP is a test that does not apply to this file.
5. **After you edit the file.** Save it, then press Disconnect and Connect on its row: each Connect starts the file afresh, so it need not be unlinked and added again. If you changed its key boxes, the row shows the new ones after that Connect, and the file refuses to connect while one is empty: type in them and press Connect again. If it no longer starts, the row shows its error and the last lines it printed. Only a file that has moved or been renamed is unlinked and added again.
6. **Unlink.** Unlink, on the row's card, disconnects it, takes it off the list and deletes the keys saved for it. It leaves your file alone, and anything the adapter kept in its own folder. Linked brokers are kept in `~/.brue-connect/` (`brokers.json`, and one private folder per broker under `state/`).

## Custom indicators

Indicators are one Python file each and register themselves with a decorator; the terminal computes them in the engine and draws them on the chart like any built in.

```python
from lse_terminal import indicator

@indicator("my_ind", title="My Ind", overlay=True,
           params={"length": {"type": "int", "default": 20, "min": 1, "max": 500}})
def my_ind(df, length=20):
    return df["close"].rolling(length).mean()
```

- The function receives the candle DataFrame (`ts`, `open`, `high`, `low`, `close`, `volume`) and each parameter as a keyword argument.
- `params` is a dict keyed by parameter name; each value is a dict with `type` (int, float, bool, str) and optional `default`, `min`, `max`. The parameter editor is generated from it.
- Return a Series for one line, or a DataFrame for one line per named column, the same length as `df`. `overlay=True` draws on the price chart, `False` in its own pane. Per column render hints go in `styles`, for example `styles={"hist": {"kind": "histogram"}}`.
- Save from the editor and the indicator appears in the Indicators list under Your indicators; the draft previews live on the charted symbol while you type. Files live in `~/.config/lse-terminal/indicators/` and load with the engine. Pine Script indicators (`.pine`: "+ New indicator (Pine Script)") sit in the same folder; the chart runs them itself, on its own bars.

## Where things live on this computer

Everything the terminal writes sits under one folder, `~/.config/lse-terminal/` (on Windows that is `C:\Users\<you>\.config\lse-terminal\`), and can be moved with the `LSE_TERMINAL_CONFIG_DIR` environment variable.

| Path | What it holds |
|---|---|
| `config.json` | Your LSE key and settings, owner only permissions |
| `data/` | Imported datasets as normalised CSV, plus `manifest.json` |
| `workspace.json` | Your chart drawings, layouts and settings, starred instruments, and your dashboards |
| `workspace/` | Your strategy files and scripts (the WORKSPACE and BACKTEST explorer) |
| `notebooks/` | One JSON per notebook, images in `assets/` |
| `indicators/` | Your custom indicators (.py and .pine) |
| `ml/datasets/` | Datasets built for machine learning |
| `ai-workspace/` | The agent brief, `GUIDE.md`, `context.json`, `strategy.py`, `backtest.py`, `USER.md`, checkpoints, `tested_runs.json` |
| `chats/` | Your assistant conversations |
| `assistant_memory.json` | What the agent has been asked to remember about you |
| A broker's state folder | That broker's credentials and tokens, written by the engine, and whatever its adapter keeps there (the starter adapter keeps its practice account in it) |

## Desktop app and hosted preview

The downloaded app is the full product. A hosted preview of the same interface runs on the LSE website with LSE data already connected; it exists to look around, and everything that writes files or runs your code is switched off there.

- **Hosted preview does not have:** MY DATA imports and the library writes, WORKSPACE (file writes and the terminal), backtests and walk forward and Monte Carlo (they execute your Python), machine learning runs, notebooks (read only preview), the data visualisation file upload (paste and library datasets still work), the in app PDF reader (papers open as links), custom indicators, model fits, broker connections (the ticket drives the LSE demo only), your own AI agent, the connection control (no per user keys) and the update button. The manual bar replay, the charts, the screener, options, news, economics and research articles work.
- **Local browser instead of the desktop window.** Everything works except the screenshot the agent gets before each turn and absolute paths from the Attach file picker, both of which need the desktop shell.
- **Updates.** The desktop app checks for a newer release and the UPDATE button appears in the header when there is one; the hosted preview is redeployed rather than self updated.

## Privacy: what leaves your machine

Your data files, strategies, notebooks, chats and broker credentials stay on your disk, and so do the prices of a broker whose terms license them to you alone, with the P/L and margin worked from them: they go to neither assistant, nor into a screenshot (see Connections and keys, *A broker's terms*). Five things leave it, each only when you use the feature.

- **Your LSE key** goes to London Strategic Edge with every live data, databank and assistant request, from your engine, never from the page.
- **Assistant messages.** Managed turns send your message and terminal context to your Backtesting IDE. Personal connections send your chat and chart symbol and timeframe to your chosen endpoint. Enabled tools also send their results there.
- **Your own agent's traffic** goes to its vendor (Anthropic or OpenAI) under your account: your messages, the brief, and whatever files it reads on your machine as part of a turn.
- **Broker credentials** go to the broker's own adapter on your machine and from there to that broker only. The engine stores them locally; London Strategic Edge never sees them.
- **Web tools.** The desktop reader opens PDFs held by the LSE research library and caches them on your computer. Other papers open at their source. CLI browsing uses your connection. Hosted IDE web tools depend on the service available to your account.

## Keyboard and mouse quick reference

The shortcuts and pointer gestures the terminal answers to, page by page.

- Escape closes the open overlay: the Connections screen, the indicator editor, the screener profile card, the research reader, the chart layout panel, a position menu, and cancels a drawing in progress. Escape or Backspace deletes the selected drawing.
- Enter submits the key fields and the template name; Enter sends a chat message.
- Chart: drag to pan, wheel to zoom, drag the price scale to free it (Auto resets), right click for the chart menu, drag the divider between price and indicator panes.
- Watchlist and library: click to chart or select; right click a dataset for Rename and Delete; drag a dataset into a folder.
- Account dock: left or right click a position row for the close menu; drag the dock's top edge to resize.
- Right rail: drag its left edge to resize; the double chevron folds it; the handle under the ticket folds the ticket in steps so the assistant is longer, double click for the smallest or the whole ticket. Type `/` in the composer for the command menu.
- Windows: Ctrl+Shift+N opens the view you are on in a new window; Ctrl-click or middle-click a rail tab or sub view opens that one in a new window.
- Dashboard: drag a widget's title onto another to reorder; drag its corner to resize; in the editor Ctrl+Enter runs, Ctrl+S saves, Escape closes.
- Notebook: V H T N C M P G E I and the shape letters L A R O Y D S select tools; Ctrl+Z, Ctrl+Shift+Z, Ctrl+0.
- News globe: drag rotates, wheel or pinch zooms, double click open ocean resets.

## Common questions

The questions new users ask most, with the answer and where in the app it lives.

- **Why does my chart say Historical sample?** The terminal can display a dated example when the guest feed is unavailable or the selected contract has no public equivalent. The chart names the instrument shown. Enter the indicated key above the chart to open the full feed for your selected instrument.
- **RUN says the pinned dataset is missing.** The file's `# run:` line names a dataset that is not in your library. Import or download it, or click a dataset in the library to rewrite the pin.
- **The assistant delivered a strategy but no numbers.** It always runs the code first; if the numbers are missing, the run failed and the message says why. Ask it to fix and rerun.
- **My strategy has zero trades.** Loosen the entry conditions or check the timeframe: hourly parameters on daily data rarely fire. The assistant loosens parameters itself for up to three attempts.
- **Where did my import go?** MY DATA prints the on disk path with an open folder link; the library tree shows it under DATA, in the folder you chose.
- **A model card says SETUP.** Its libraries are not installed. Select the model and press Install in the banner; pip streams into the terminal's own Python and the tag disappears when it finishes.
- **Can I use more than one monitor?** Yes. NEW WINDOW in the header, or Ctrl-click any tab, opens it in its own window; the desktop app puts it on a free monitor and remembers the arrangement.
- **Can I build my own display of the data?** Yes: WORKSPACE > DASHBOARD. Start from an example (the put/call ratio is the first) and edit its code.
- **Can I use my own AI?** Yes: pick Claude or ChatGPT in the rail's provider menu, install if asked, sign in with your own account. It gets the terminal's tools and this walkthrough.
- **Does the terminal trade for me?** No. The ticket and dock are manual, and an assistant can only propose an order, as a card in the chat that you place with your own press. Strategies backtest; they do not place orders.
- **How do I ask about the terminal itself?** Ask the assistant. It has this walkthrough in front of it every turn and reads the full section before answering in detail.

## Glossary

The terms this walkthrough and the interface use, in alphabetical order, each with a one line definition.

- **Account dock.** The strip under the chart on MARKETS showing balance, equity, open P&L, margin and leverage, with Positions and History tabs.
- **Algo Development.** The BACKTEST mode with the code editor, the library as explorer, RUN, and the terminal dock; where strategies are written and backtested.
- **Alternative dataset (series).** An imported table with a time column that is not candles; readable inside a strategy through `data["NAME"]`.
- **Assistant.** The right rail offers DeepSeek and GLM on LSE credits, personal model endpoints and your own agent CLI.
- **Autonomy.** How much your own agent may do without asking: Ask, Auto edit, or Full auto.
- **Backtest.** Running a strategy file over historical candles and reading the resulting trades, equity curve and statistics.
- **Bar replay.** The MANUAL mode: the chart advances one candle at a time from a chosen date and you trade it by hand.
- **Blueprint.** A short Python script that trains one machine learning model through `lse_terminal.ml.blueprint.train(...)`; the ML page writes it, you edit and run it.
- **Brief.** The document your own agent receives on its first turn: what the app is, where your data lives, the strategy contract, the tools, this walkthrough, and your USER.md.
- **Candles.** Open, high, low, close and volume per bar; the dataset kind that charts and backtests use.
- **Dashboard.** WORKSPACE > DASHBOARD: a board of widgets you code yourself, or answers you pinned from the chat, saved on this computer.
- **Databank.** The recorded history behind the platform, downloadable into your library by symbol and timeframe with your key (Import market data → LSE).
- **Dataset.** One entry in your library: an imported file, a databank download or a sample, with a symbol, a kind and a timeframe.
- **Pack.** A `.lsepack` file that shares skills, tools, pinned answers or boards. Use **Export…** and **Import a file** in the Toolbox.
- **Drawdown.** The largest fall in equity from a peak to the following trough, in money and in percent.
- **Engine.** The local Python server behind the app: it serves the interface, runs strategies, trains models and reads and writes your files.
- **Extended stats.** The second block of backtest statistics: VaR 95 and 99, CVaR, Sortino, Calmar, annualised return and volatility, exposure, average bars held.
- **Kind.** What a dataset is: candles (chartable, backtestable) or series (alternative data).
- **Level 3 data.** Order by order futures flow, shown as an order stacking ladder and the order flow; only for keys whose plan carries it.
- **Library.** Every dataset, strategy file and notebook on this machine, shown as one tree on the left of BACKTEST, MY DATA and WORKSPACE.
- **LSE API key.** A key for one LSE data product. Global Markets, CME Group and Nasdaq each have their own keys. In your account, open the product and copy its active key. [LSE API keys](https://londonstrategicedge.com/data#api)
- **Manifest.** The `manifest.json` next to your imports that records what each dataset is (name, kind, rows, timeframe, folder, columns, span).
- **MCP.** The protocol through which your own agent, or any other local MCP client, calls the terminal's tools; served at `/mcp` on the engine.
- **Monte Carlo.** Resampling a strategy's closed trade P&L many times to see the spread of outcomes: drawdown percentiles and risk of ruin.
- **Pin line.** The first line of a strategy, `# run: SYMBOL TIMEFRAME`, naming the dataset it trades; RUN and the assistant's tools target it.
- **Plots.** A dict a strategy may leave, name to per bar series, drawn as small panes above the run console.
- **Profit factor.** Gross profit divided by gross loss over all closed trades.
- **Provider.** The chart can use LSE, Databento, Massive, a broker that supplies candles, or imported data in your library.
- **Sample datasets.** The ten datasets seeded on first launch (GOLD, EURUSD, SPX500, BTCUSD, SILVER, BRENT, USDJPY, NAS100, AAPL, USYIELDS) so the app works with no key.
- **Libraries panel.** Opened from the libraries badge in the MACHINE LEARNING header: every optional library with installed or not, version, download size and date, the models it unlocks, and Install buttons.
- **SETUP tag.** The mark on a machine learning model card whose libraries are not installed yet; the Install banner under the model (or the Libraries panel) puts them in place, then the tag goes.
- **Screen map.** The description of every panel and its live values that the app hands the assistant each turn, so it knows what is on your screen.
- **Secondary bar.** The row under the rail tabs listing the active tab's sub views (PRICE & CHARTS, OPTIONS, NEWS, SCREENER under MARKETS, and so on).
- **Sharpe ratio.** Return per unit of volatility of the strategy's equity curve, as the engine computes it for every run.
- **Starter strategies.** The seven example strategy files seeded into `workspace/strategies/` on first open.

- **Strategy.** A plain Python file that reads `df` (and optionally `params` and `data`) and leaves a `trades` list; nothing to import, no base class.
- **Template (chart).** A saved chart setup: symbol, timeframe, chart type, indicators with parameters, appearance; applied from Templates or the right click menu.
- **Tested run registry.** The engine's record of every strategy the assistant successfully backtested, used to stamp the pin line on code sent to the IDE.
- **Timeframe.** The bar size: tick, 1s, 30s, 1m, 5m, 15m, 30m, 1h, 4h, 1d, 1w on LSE data; an imported file has one native timeframe.
- **To strategy IDE.** The button on a Python code block in chat that files the code in your workspace, pinned to the dataset it was tested on.
- **Trade ticket.** The order panel at the top of the right rail on MARKETS: sell at bid, buy at ask, size, stop and target, margin figures.
- **USER.md.** Your own standing instructions to the assistant, edited from the gear in the rail and appended to everything the agents are told.
- **Walk forward.** Sweeping a strategy's parameters on each training window and measuring on the untouched window after it, fold by fold, with an efficiency ratio.
- **Watchlist.** The left column on MARKETS: every live instrument in category folders with logo, name, price and spread.
- **Widget.** One tile of a dashboard: a title, a size, a refresh period and a few lines of JavaScript that read the terminal's data and draw it, or a pinned answer that asks its tool again. (The rail's NEWS, CALENDAR, OPTIONS and QUOTES cards on MARKETS are ready made and take no code.)
- **Win rate.** Winning trades as a share of all closed trades.
- **Workspace.** The folder of your strategy files and scripts, `~/.config/lse-terminal/workspace/`, shown in the BACKTEST and WORKSPACE explorers.
