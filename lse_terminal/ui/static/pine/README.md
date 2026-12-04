# The chart's Pine Script worker

This folder is one program, licensed under the GNU Affero General Public License, version 3 only (`LICENSE`):

- `pinets.min.browser.js`: the PineTS engine, (C) LuxAlgo, AGPL-3.0-only, **unmodified**, the browser build of
  `pinets@0.13.1` from the public npm registry (`npm pack pinets@0.13.1`, `package/dist/pinets.min.browser.js`;
  sha256 `dbc3e05a33a127e784737e90991cbb0bad85204b7e2cae167dd0f1e0678e7379`). Its source: https://github.com/LuxAlgo/PineTS
- `pine-worker.js`: (C) London Strategic Edge, AGPL-3.0-only. It is its own source. It gives the engine the bars of the
  chart it was started for, runs one script, and turns what the engine returns into plain data.

The app starts it as a worker and shares no code with it. A script and the chart's bars go in as one message; numbers,
colours and words come back as one message. Nothing of the terminal's own code is part of this program, and nothing of
this program is built into the terminal's chart bundle.

A script runs on the user's own computer. "Pine Script" is a trademark of TradingView, Inc.; London Strategic Edge and
this program are not affiliated with, endorsed by or provided by TradingView.
