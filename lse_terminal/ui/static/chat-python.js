/* A requested Python chart indicator uses the local candle-math interpreter. */
const ChatPython = (() => {
  const instruction = `Create the requested chart study in Python. Return one fenced lse-chart JSON block ({} preserves the chart, otherwise use symbol/timeframe), then a fenced python block per indicator. Use this terminal's Python chart interface:
from lse_terminal import indicator

@indicator("typical_mean", title="Typical price average", overlay=True)
def typical_mean(df):
    typical = (df["high"] + df["low"] + df["close"]) / 3
    return typical.rolling(3).mean()

Implement the user's actual calculation. Choose overlay=True for a price overlay or False for a separate pane. Use numeric local assignments, df.open/high/low/close/volume or df["close"] syntax, + - * /, rolling(window, min_periods=...).mean()/sum()/min()/max()/median()/std(), ewm(span=N, adjust=False).mean(), abs(), clip(lower=..., upper=...), diff(), shift(), pct_change(), cumsum() and fillna(number). Use nonnegative shifts and positive lookbacks up to 5000. For several lines, import pandas as pd and return pd.DataFrame({"Fast": fast, "Slow": slow}). Use only the indicator decorator and one function with df as its only argument. The terminal verifies finite output on the requested chart's OHLCV bars before it applies the study. Keep unsupported calculations available as an editable Python draft and explain any specific missing input or chart operation.`;

  function requested(text, task='auto') {
    if (task && !['auto','chart'].includes(task)) return false;
    const words = String(text || '');
    if (!/\bpython(?:3)?\b|\.py\b/i.test(words)) return false;
    if (/\b(?:no|without|(?:do\s+not|don['’]t|never|avoid)(?:\s+use|\s+using)?|instead\s+of|rather\s+than)\s+python\b/i.test(words)) return false;
    if (/\b(?:backtest(?:ing)?|strateg(?:y|ies))\b/i.test(words)) return false;
    if (/\b(?:import|install|download|export)\b/i.test(words)
        && !/\b(?:indicator|study|oscillator|overlay|plot)\b/i.test(words)) return false;
    if (/\b(?:explain|describe|(?:how|what|why) (?:do|does|is|are|would|to))\b/i.test(words)) return false;
    if (/\b(?:prefer(?:ably)?|ideally)\s+pine(?:\s*script)?\b/i.test(words)) return false;
    if (ChatCharts.intent(words, 'auto')) return true;
    if (/\b(?:calculate|compute|implement|use)\b/i.test(words)
        && /\b(?:indicator|study|oscillator|overlay|ema|sma|atr|vwap|rsi|macd|moving average)\b/i.test(words)) return true;
    return task === 'chart' && /^\s*(?:(?:please )?(?:use|switch to|(?:do|rewrite) (?:that|it) in) )?python(?:3)?[.! ]*$/i.test(words);
  }

  function parse(text) {
    const plan = ChatCharts.parse(text, 'python');
    return plan && {...plan, language:'python'};
  }

  function livePreview(text) {
    return ChatCharts.livePreview(text, 'python');
  }

  function title(source) {
    const declaration = /@indicator\s*\(([\s\S]*?)\)\s*(?:\r?\n)/.exec(source);
    if (!declaration) return 'Python indicator';
    const match = /\btitle\s*=\s*(["'])((?:\\.|(?!\1)[^\\\r\n])*)\1/i.exec(declaration[1])
      || /^\s*(?:name\s*=\s*)?(["'])((?:\\.|(?!\1)[^\\\r\n])*)\1/.exec(declaration[1]);
    return match && match[2] ? match[2].replace(/\\(["'\\])/g, '$1') : 'Python indicator';
  }

  function candleRow(bar) {
    return Array.isArray(bar) ? bar.slice(0, 6) : [bar.time, bar.open, bar.high, bar.low, bar.close, bar.volume ?? null];
  }

  function candleRows(bars) {
    return bars.slice(-5000).map(candleRow);
  }

  async function calculate(payload) {
    const response = await fetch('/api/ai/chart-python', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)
    });
    let result;
    try { result = await response.json(); } catch { /* An HTTP failure can have an empty response. */ }
    if (!response.ok || !(payload.names ? result?.indicators : Array.isArray(result?.items))) {
      const error = new Error(typeof result?.detail === 'string' ? result.detail : 'The terminal could not verify this Python study.');
      if (response.status === 400) error.pineDiagnostic = true;
      throw error;
    }
    return result;
  }

  async function verify(scripts, bars, {save=false}={}) {
    return (await calculate({scripts, bars:candleRows(bars), save})).items;
  }

  async function preview(source, bars) {
    const scripts = Array.isArray(source) ? source : [source];
    const {candles, indicators} = await calculate({scripts, bars:candleRows(bars), save:false, preview:true});
    return {candles, indicators};
  }

  const watching = new WeakMap();
  function selection(state) {
    if (state.hosted || !state.candleData?.length || typeof state.provider !== 'string'
        || !state.activeIndicators?.some(i => i?.name?.startsWith('chart_py_'))) return null;
    const chart = [state.provider, state.symbol, state.timeframe].join('|');
    if (state.candleKey !== chart) return null;
    const ids = state.activeIndicators.map(i => i.name)
      .filter(id => state.indicatorSpecs?.some(spec => spec.name === id && spec.kind === 'chart-python'));
    if (!ids.length) return null;
    const account = typeof TerminalModels === 'undefined' ? null : TerminalModels.state?.account_revision;
    const brokerAccount = state.provider.startsWith('broker:') && typeof brokerPicker !== 'undefined'
      ? brokerPicker.rows?.find(entry => 'broker:' + entry.broker === state.provider)?.account_id : null;
    return {ids, key:JSON.stringify([chart, state.loadSeq, account, brokerAccount, ids])};
  }

  // Keep one local calculation in flight. A busy tape supplies the most recent
  // batch every two seconds, while toolbar repaints with identical bars cost no request.
  function sync(state, repaint) {
    const selected = selection(state);
    let job = watching.get(state);
    if (job && job.key !== selected?.key) {
      clearTimeout(job.timer);
      watching.delete(state);
      job = null;
    }
    if (!selected) return;
    const missing = selected.ids.some(id => !state.engineIndicators?.[id]);
    if (!job) {
      job = {key:selected.key, timer:null, busy:false, seen:null, tail:null, version:0, missing:false, lastRows:null};
      watching.set(state, job);
    }
    const tail = [state.candleData.length, ...candleRow(state.candleData.at(-1))].join('|');
    if (job.seen === state.candleData && job.tail === tail && job.missing === missing) return;
    job.seen = state.candleData;
    job.tail = tail;
    job.missing = missing;
    job.version++;
    if (job.timer || job.busy) return;

    function current() {
      return watching.get(state) === job && selection(state)?.key === job.key;
    }
    async function refresh() {
      job.timer = null;
      if (!current()) return;
      const version = job.version;
      const rows = candleRows(state.candleData);
      const previous = job.lastRows;
      if (!job.missing && previous?.length === rows.length
          && rows.every((row, i) => row.every((n, col) => n === previous[i][col]))) return;
      job.busy = true;
      try {
        const {indicators} = await calculate({names:selected.ids, bars:rows});
        if (!current()) return;
        job.lastRows = rows;
        job.missing = false;
        state.engineIndicators = {...state.engineIndicators, ...indicators};
        repaint();
      } catch { /* A later candle can recover from a temporary engine failure. */ }
      finally {
        job.busy = false;
        if (current() && job.version !== version) job.timer = setTimeout(refresh, 2000);
      }
    }
    job.timer = setTimeout(refresh, 2000);
  }

  return {requested, instruction, parse, livePreview, title, verify, preview, sync};
})();
if (typeof module === 'object' && module.exports) module.exports = ChatPython;
