/* The chart attached to a chat reply. Only completed replies can open a chart. */
const ChatCharts = (() => {
  const instruction = `For a request to draw, design an indicator, mark a pattern or open a chart, create the visual in Pine Script on the chart's OHLCV bars. Return one fenced lse-chart JSON block ({} keeps the current instrument and timeframe), then a separate fenced pine block for each complete //@version=6 indicator. For an explicit target use its exact provider symbol and interval. Use overlay=true for price drawings and overlay=false for a separate pane. Choose visuals to express the user's idea: lines, range boxes, conditional signals, labels, bands with fill, session shading with bgcolor, or a compact table. Combine drawings and calculations in one study where they belong together. Use if/else, var, inputs, ta, math and bounded numeric for loops. Use a loop counter for historical offsets. Chart studies receive OHLCV only. The desktop opens the native order map for live resting orders. Use line.new, box.new, label.new, table.new/table.cell, str.tostring, plotshape as needed. Use Pine’s standard color constants or a hex literal for other colours (for example #FFBF00 for amber). Use time(timeframe.period, session, timezone) for a session and timeframe.change("D") to roll intraday high/low tracking. Evaluate every history-dependent calculation on all bars, outside barstate.islast and other conditionals. For the last N completed bars, use top = ta.highest(high[1], N) and bottom = ta.lowest(low[1], N) at top level. For a box across N completed bars, use bar_index - N and bar_index - 1 as its horizontal bounds. Format label and table prices with enough decimal places to distinguish the levels. Limit creation or updates of a latest-only box or table to barstate.islast. Derive levels from actual bars. Use same-instrument request.security only for supported higher intervals; for yesterday's high/low track the previous completed trading day directly on the intraday bars: keep the running day's high and low in their own variables, and when timeframe.change("D") is true copy them into the previous-day variables before starting the new day from the current bar. For a rare signal, plot its reference level too. Use bgcolor for shading. Do not invent trade executions, order-book data, future bars or another instrument. For an indicator request, write the Pine study and include the chart action even if the user never mentions Pine. The terminal checks and opens the chart. Give a box or a line two different bar indices: a box whose left and right are the same bar has no width. Put a label for the newest bar at bar_index with style=label.style_label_right, which keeps its text inside the chart; a label at bar_index + N is off screen. Test for a missing value with na(x), never with == na or != na. Anchor a clock time in UTC with hour(time, "UTC") and minute(time, "UTC"). Always return a study. When the request leaves something open, choose the most common reading, draw it, and say in one short sentence before the blocks what you chose; a reply that is only a question draws nothing.`;
  const offer = "If the user wants something visual on their market chart, you can offer an Open chart action. Include one fenced lse-chart JSON block with the symbol and timeframe ({} uses the current chart), and complete Pine v6 indicator code in fenced pine blocks. Answer ordinary questions directly.";
  const tags = new Set(['pine', 'pinescript', 'pine-script']);
  const pythonTags = new Set(['python','py']);
  const pineTokens = /\/\/[^\n]*|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|#[\da-f]{6}(?:[\da-f]{2})?\b|\b(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?|[A-Za-z_]\w*|[&<>]/gi;
  const controls = new Set('if else switch for to by in while break continue and or not'.split(' '));
  const types = new Set('var varip const simple series int float bool color string line box label table array map matrix type method enum true false na'.split(' '));
  const seriesNames = new Set('open high low close volume time time_close hl2 hlc3 ohlc4 bar_index last_bar_index'.split(' '));
  function pineHTML(source) {
    const escape = t => t.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    return source.replace(pineTokens, (word, offset) => {
      let css;
      if (word.startsWith('//')) css = 'hl-c';
      else if (/^["']/.test(word)) css = 'hl-s';
      else if (/^[#.\d]/.test(word)) css = 'hl-n';
      else if (controls.has(word)) css = 'hl-kc';
      else if (types.has(word)) css = 'hl-kd';
      else if (seriesNames.has(word) || source[offset+word.length] === '.') css = 'hl-v';
      else if (/^\s*\(/.test(source.slice(offset+word.length,offset+word.length+24))) css = 'hl-f';
      return css ? '<span class="'+css+'">'+escape(word)+'</span>' : escape(word);
    });
  }
  const painted = new WeakMap();
  function paintPine(pre, source) {
    const previous = painted.get(pre);
    if (previous === source) return;
    let start = 0;
    if (previous && source.startsWith(previous) && pre.lastChild) {
      // Only the final line can still change colour as a token arrives.
      start = previous.lastIndexOf('\n') + 1;
      pre.lastChild.remove();
    } else pre.replaceChildren();
    const lines = source.slice(start).split('\n');
    pre.insertAdjacentHTML('beforeend', lines.map((line,i) =>
      '<span>'+pineHTML(line)+(i+1<lines.length ? '\n' : '')+'</span>').join(''));
    painted.set(pre, source);
  }
  function sourceReply(scripts, target = {}, prose = '', language = 'pine') {
    let width = 3;
    for (const source of scripts) for (const match of source.matchAll(/^[ \t]*(\x60{3,})[ \t]*$/gm))
      width = Math.max(width, match[1].length + 1);
    const fence = '\x60'.repeat(width);
    return [prose, fence+'lse-chart\n'+JSON.stringify(target)+'\n'+fence,
      ...scripts.map(source=>fence+language+'\n'+source.trimEnd()+'\n'+fence)].filter(Boolean).join('\n\n');
  }
  const maxStudies = 16;
  const countNames = ['zero','one','two','three','four','five','six','seven','eight','nine','ten','eleven','twelve','thirteen','fourteen','fifteen','sixteen'];
  function requestedCount(text) {
    const match = /\b(?:add|apply|put|make|create|build|plot|draw|want|need)\s+(?:exactly\s+)?(\d+|[a-z]+)\s+((?:separate\s+|different\s+|distinct\s+)?(?:\d+-(?:period|day|bar|minute|hour)\s+)?(?:[a-z][\w-]*\s+){0,3})(?:indicators?|stud(?:y|ies)|overlays?)\b/i.exec(text);
    if (!match || /^(?:period|day|bar|minute|hour)s?\s/i.test(match[2])) return 0;
    return Math.max(0, /^\d+$/.test(match[1]) ? Number(match[1]) : countNames.indexOf(match[1].toLowerCase()));
  }
  function previewOnly(text) {
    return /\b(?:preview only|(?:just|only) (?:show|preview|write) (?:me )?(?:the )?(?:code|source|script)|(?:source|script|code) only|(?:don['’]t|do not|never)(?:\s+\w+){0,2}\s+(?:apply|add|open|plot|draw|change)|without (?:applying|adding|opening|plotting|changing)|before (?:you )?(?:apply|add|opening|applying|adding))\b/i.test(text);
  }
  // A partial answer is display-only. Keep chart JSON, other languages and
  // inline provider notes out of the live code view, even across split chunks.
  function livePreview(text, language = 'pine') {
    const supported = language === 'python' ? pythonTags : tags;
    const scripts = [];
    let fence = '', pine = false, hidden = false, header = false, source = '';
    for (const line of String(text).split(/\r?\n/)) {
      if (/<[|｜]/.test(line)) break;
      if (/<\/?think>/i.test(line)) {
        hidden = line.toLowerCase().lastIndexOf('<think>') > line.toLowerCase().lastIndexOf('</think>');
        pine = false; fence = ''; continue;
      }
      if (hidden) continue;
      if (fence) {
        if (line.trim() === fence) { fence = ''; pine = false; continue; }
        if (!pine || scripts.length > maxStudies) continue;
        if (!header) {
          if (!line.trim()) continue;
          header = /^\s*\/\/@version=\d+\s*$/.test(line);
          if (!header) { pine = false; continue; }
        }
        source += line + '\n';
        scripts[scripts.length - 1] = source.slice(0, 32000);
      } else {
        const open = /^ {0,3}(\x60{3,}|~{3,})([\w+-]*)\s*$/.exec(line);
        if (!open) continue;
        fence = open[1]; pine = supported.has(open[2].toLowerCase()) && scripts.length < maxStudies;
        if (pine) { scripts.push(''); source = ''; header = language === 'python'; }
      }
    }
    return scripts.filter(Boolean);
  }
  const drawVerb = /\b(?:draw|plot|mark|highlight|shade|annotate|overlay|paint|colour|color|label|box|map|visuali[sz]e|flag|outline|circle|trace)\b/i;
  const makeVerb = /\b(?:make|build|create|write|design|code|give|add|apply|put|show|open|display|track|detect|identify|signal|pin|project|graph|chart)\b/i;
  const visual = /\b(?:charts?|candles?|bars?|indicators?|stud(?:y|ies)|signals?|panes?|oscillators?|overlays?|moving averages?|ema|sma|rsi|macd|atr|vwap|bands?|channels?|breakouts?|sessions?|opening range|levels?|highs?|lows?|gaps?|pivots?|crossovers?|supports?|resistances?|zones?|divergences?|retracements?|swings?|trend ?lines?|momentum|heat ?maps?|dashboards?|volume spikes?|price action|volume|liquidity|ranges?|averages?|crosses|breaks|sweeps?)\b/i;
  // "supertrend", "RSI 14", "bollinger bands 20 2": a message that is only a study's name asks for it on the chart.
  const studyName = /^(?:(?:the|a|an)\s+)?(?:\d{1,3}\s+)?(?:super ?trend|(?:anchored\s+)?vwap|rsi|macd|ema|sma|wma|hma|moving averages?|bollinger(?:\s+bands?)?|keltner(?:\s+channels?)?|donchian(?:\s+channels?)?|ichimoku(?:\s+cloud)?|atr|adx|dmi|stoch(?:astic)?(?:\s+rsi)?|parabolic\s+sar|psar|pivots?(?:\s+points?)?|obv|cci|mfi|williams\s*%?\s*r|awesome\s+oscillator|fair\s+value\s+gaps?|fvg|zig ?zag|squeeze(?:\s+momentum)?)(?:\s*\(?\s*\d{1,3}(?:\s*[, ]\s*\d{1,3}(?:\.\d+)?){0,3}\s*\)?)?(?:\s+(?:indicator|study|overlay))?\s*[.!]?\s*$/i;
  function intent(words, task) {
    if (task === 'chart') return true;
    if (task && task !== 'auto') return false;
    // "pin Apple's closes to my dashboard" keeps an answer on WORKSPACE > DASHBOARD (dash-pins.js): the assistant's
    // work, not a drawing on the chart ("pin" is a making verb and "dashboard" a chart word below; 2026-12-10).
    if (/\b(?:pin|keep|add|put)\b[^.!?;\n]*\b(?:to|on|onto)\s+(?:my|the)\s+(?:\w+\s+)?dashboards?\b/i.test(String(words))) return false;
    if (studyName.test(String(words).trim())) return true;
    // A request for a strategy or a backtest is not a chart request, whatever
    // else it says: "write a strategy, backtest it and show me the trades on
    // the chart" was split at "and show", the last clause read as a chart
    // request, and the turn drew two indicators and tested nothing
    // (2026-12-04). The backtest path opens the chart with its trades itself.
    if (/\b(?:backtest(?:s|ed|ing)?|strateg(?:y|ies))\b/i.test(String(words))) return false;
    // Nor is a request to make, change or run one of the person's tools (engine/user_tools.py):
    // "make me a tool that gives ... over the last five sessions" was sent off as a chart script with no tools.
    if (/\b(?:make|build|create|write|save|change|edit|update|run|use)\b[^.!?\n]{0,40}?\btools?\b|\bmy tools?\b/i.test(String(words))) return false;
    // Nor one to put the person's things in a pack to share (engine/packs.py), nor one naming a tool
    // of theirs by its name: "put my gap_scan tool ... into one pack" was sent off as a Pine script called Gap Scan.
    if (/\bpacks?\b|\.lsepack\b|\bexport\b[^.!?\n]{0,60}\b(?:tools?|skills?|boards?|dashboards?)\b|\bmy\s+[\w-]+\s+(?:tool|skill)s?\b/i.test(String(words))) return false;
    const clauses = String(words).split(/[.!?;\n]+|\b(?:and then|and also|then|but|and (?=(?:please |also )?(?:draw|add|mark|plot|shade|open|make|build|show|explain)\b))\s*/i);
    return clauses.some(clause => {
      const t = clause.trim().replace(/^(?:now|also)\s+/i, '');
      if (!t || /\b(?:how (?:do|does|can|would|should|to)|what (?:is|are|does)|explain|describe|why|don['’]t|do not|without (?:drawing|plotting)|backtest(?:ing)?|strateg(?:y|ies))\b/i.test(t)) return false;
      if (drawVerb.test(t) && (visual.test(t) || /^(?:please\s+|(?:could|can|would) you\s+)?(?:draw|plot|shade|annotate|overlay|paint|graph)\b/i.test(t))) return true;
      return ((makeVerb.test(t) || /\b(?:I (?:want|need|would like)|I['’]d like|can I have|could I have)\b/i.test(t)) && visual.test(t)) || /^\s*(?:(?:please|can you)\s+)?(?:open|chart|plot|show)(?: me)?\s+(?:[A-Z]{2,8}\/[A-Z]{2,8}|(?:CME|NASDAQ):[A-Z0-9._-]+|[A-Z]{1,5})(?:[.!?]|\s+(?:at|on|with)\b|$)/.test(t.replace(/^(Open|Chart|Plot|Show)\b/, v=>v.toLowerCase()));
    });
  }
  // A request to OPEN the Level 3 book or its map, which the page carries out itself with no model. Only that: the
  // book or the map named after its verb in one clause, in a message that asks nothing else. A question, or work to be
  // done on the orders (find, replay, compare, count), is the model's, which is given the open book's replay
  // (exchangeBooks.sessionBrief). Until 2026-12-04 a phrase anywhere and a verb anywhere were enough, and "did resting
  // orders get pulled [...] Show me the book before and after" was answered "Opened the Level 3 order book".
  const bookWords = /\b(?:order[ -](?:book[ -])?(?:heat[ -]?)?map|depth[ -](?:heat[ -]?)?map|(?:level[ -]?3|l3|individual|resting)[ -]+(?:orders?|order books?|queues?)|orders at (?:a |each )?price)\b/i;
  const bookWork = /\?|\b(?:find|biggest|largest|smallest|fastest|replay|compare|analy[sz]e|calculate|compute|measure|count|average|summar(?:y|i[sz]e)|how (?:many|much|big|far|fast)|did|tell me|before and after)\b/i;
  // Words about the order book itself: its orders, its best prices, its mid. With a Level 3 book open, a message that
  // speaks of them is work on that book (exchangeBooks.sessionWork) and never a drawing for the chart: the candles a
  // chart script reads hold none of it. ("Mark the decisive events" of a book replay was sent off as a Pine drawing.)
  const aboutBookWords = /\b(?:level[ -]?3|l3|order[ -]?book|resting orders?|mid[ -]?price|best (?:bid|ask|offer|quote)s?|order[ -]?flow)\b/i;
  const aboutBook = text => aboutBookWords.test(String(text));
  function orderMapRequest(text, task) {
    if (task && !['chart','auto'].includes(task)) return null;
    const words = String(text).trim();
    if (!bookWords.test(words)) return null;
    if (/\b(?:backtest|strategy|order blocks?|why|explain|describe|what (?:is|are)|how (?:do|does|would|can|to)|don['’]t|do not|never)\b/i.test(words)) return null;
    if (bookWork.test(words)) return null;
    if (!words.split(/[.!;\n]+/).some(clause => {
      const at = clause.search(bookWords), lead = at < 0 ? '' : clause.slice(0, at);
      return at >= 0 && (makeVerb.test(lead) || drawVerb.test(lead) || /\b(?:watch|inspect|want|need)\b/i.test(lead));
    })) return null;
    const qualified = /\b(?:CME|NASDAQ):[A-Z0-9_-]+(?:\.[A-Z0-9_-]+)*/i.exec(words);
    const named = /\b(?:for|on|of)\s+([A-Z][A-Z0-9]{0,10}(?:[.][A-Z0-9]{1,4})?)\b/.exec(words);
    const ticker = /\b([A-Z]{1,5}[FGHJKMNQUVXZ]\d{1,2})\b/.exec(words);
    const symbol = qualified ? qualified[0].toUpperCase() : named?.[1] || ticker?.[1] || '';
    return {symbol, preview:previewOnly(words)};
  }
  function revision(text, previous) {
    if (!previous?.length || !/\b(?:change|adjust|tweak|recolou?r|move|rename|make|set|turn|thicken|thin)\b/i.test(text) ||
        /\b(?:new|another|additional|separate|distinct|backtest|strategy|explain|how to|what is|don['’]t|do not)\b/i.test(text)) return null;
    const named=previous.filter(doc => doc.title && text.toLowerCase().includes(doc.title.toLowerCase()));
    if (named.length===1) return named[0];
    return previous.length===1 && /\b(?:change|adjust|tweak|recolou?r|move|rename|make|set|turn|thicken|thin)\s+(?:only\s+)?(?:it|its|that|this|the (?:lines?|indicator|box|labels?|table|shading|colou?r|markers?|signals?))\b/i.test(text) ? previous[0] : null;
  }
  // A Pine-only reply can fulfil an explicit request to add studies to the open chart.
  // A request for a new instrument or timeframe needs a target from the model.
  function onCurrentChart(text, currentSymbol = '') {
    if (/\b(?:switch|change (?:the )?timeframe|instead|open (?:a|the|another|new)|\d+\s*(?:[smhdw]\b|minutes?|seconds?|hours?|days?|weeks?)|[a-z]{2,6}\/[a-z]{2,6}|(?:cme|nasdaq):)/i.test(text)) return false;
    const named = Array.from(text.matchAll(/\b(?:on|for|of)\s+([A-Z]{1,6})\b/g), m=>m[1]);
    if (named.some(symbol=>symbol !== currentSymbol)) return false;
    if (/\b(?:to|on|onto|over|in) (?:this|my|the)(?: current| existing)? chart\b/i.test(text)) return true;
    const tickers = text.match(/\b[A-Z]{2,6}\b/g) || [];
    return intent(text,'auto') && !/\b(?:open|switch)\b/i.test(text) &&
      tickers.every(t => /^(EMA|SMA|MACD|RSI|ATR|VWAP|UTC|GMT|ADX|BB|OBV|CCI|OHLCV?|FX)$/.test(t));
  }
  function chartAnswer(text) {
    return String(text || '').replace(/<think>[\s\S]*?(?:<\/think>|$)/gi,'')
      .split(/<\/think>/i).at(-1).split(/<[|｜]\s*DSML/i)[0];
  }
  function parse(text, language = 'pine') {
    const supported = language === 'python' ? pythonTags : tags;
    text = chartAnswer(text);
    const re = /^ {0,3}(`{3,}|~{3,})([\w+-]*)[^\S\r\n]*\r?\n([\s\S]*?)^ {0,3}\1[^\S\r\n]*(?=\r?$)/gm;
    let target, found = false;
    const scripts = [], rest = [];
    let end = 0;
    for (const match of text.matchAll(re)) {
      const label = match[2].toLowerCase(), code = match[3].trim();
      if (label !== 'lse-chart' && !supported.has(label)) continue;
      found = true;
      rest.push(text.slice(end, match.index)); end = match.index + match[0].length;
      if (label === 'lse-chart') {
        if (target) throw new Error('The reply contains more than one chart target.');
        try { target = JSON.parse(code); } catch { throw new Error('The chart target is incomplete or invalid.'); }
        if (!target || typeof target !== 'object' || Array.isArray(target) || Object.keys(target).some(k => !['symbol','timeframe'].includes(k))) throw new Error('The chart target accepts a symbol and timeframe.');
        for (const [k, v] of Object.entries(target)) if (typeof v !== 'string' || !v.trim() || v.length > (k === 'timeframe' ? 12 : 192) || /[\x00-\x1f]/.test(v)) throw new Error('Invalid chart '+k+'.');
      } else if (!scripts.includes(code)) scripts.push(code);
    }
    if (!found) return null;
    rest.push(text.slice(end));
    const unfinished = language === 'python' ? /^\s*(?:`{3,}|~{3,})(?:lse-chart|py(?:thon)?)\s*$/im : /^\s*(?:`{3,}|~{3,})(?:lse-chart|pine(?:script|-script)?)\s*$/im;
    if (scripts.length > maxStudies || scripts.some(s => !s || s.length > 32000) || rest.some(s => unfinished.test(s))) throw new Error('The chart reply is incomplete or exceeds 16 indicators.');
    return {target:target || {}, hasTarget:!!target, scripts, prose:rest.join('').trim()};
  }

  // Chat may express indicators using Pine series, arithmetic and plotting. Only
  // the Pine editor offers the wider language. No model-supplied JavaScript is run.
  const words = new Set(('indicator plot plotshape plotchar plotarrow barcolor bgcolor fill hline nz na fixnan last_bar_index bar_index time time_close dayofweek hour minute second dayofmonth month year weekofyear timestamp open high low close volume hl2 hlc3 ohlc4 hlcc4 true false and or not if else for to by break continue var const float int bool color string title shorttitle overlay format precision scale src source length series offset style linewidth color text textcolor location display editable show_last size trackprice histbase join transp linestyle minval maxval step defval tooltip group inline confirm minheight max_bars_back force_overlay behind_chart max_lines_count max_boxes_count max_labels_count left top right bottom x1 x2 y1 y2 x y xloc yloc extend border_color border_width border_style bgcolor text_color text_size text_halign text_valign frame_color frame_width columns rows column row position str line box label table longtitle timezone session gaps lookahead width height start_hour end_hour').split(' '));
  const members = Object.fromEntries(Object.entries({
    ta:'alma atr barssince bb bbw cci change cmo cog correlation cross crossover crossunder cum dev dmi ema falling highest highestbars hma kc kcw linreg lowest lowestbars macd max median mfi min mode mom obv percentrank percentile_linear_interpolation percentile_nearest_rank pivothigh pivotlow range rising rma roc rsi sar sma stdev stoch supertrend swma tr tsi valuewhen variance vwap vwma wma wpr',
    math:'abs acos asin atan avg ceil cos exp floor log log10 max min pow round round_to_mintick sign sin sqrt sum tan',
    input:'int float bool source color string time session timeframe', color:'aqua black blue fuchsia gray green lime maroon navy olive orange purple red silver teal white yellow new rgb from_gradient',
    plot:'style_line style_linebr style_stepline style_histogram style_cross style_area style_columns style_circles style_areabr', hline:'style_dotted style_dashed style_solid',
    shape:'circle cross xcross triangleup triangledown flag arrowup arrowdown square diamond labelup labeldown', location:'abovebar belowbar top bottom absolute', size:'auto tiny small normal large huge',
    format:'price volume percent mintick inherit', scale:'left right none', display:'all none pane price_scale status_line data_window', syminfo:'mintick ticker tickerid timezone', barstate:'islast isfirst isconfirmed ishistory isnew islastconfirmedhistory', timeframe:'period multiplier change isintraday isdaily isweekly isminutes isseconds',
    line:'new delete set_xy1 set_xy2 set_x1 set_x2 set_y1 set_y2 set_color set_style set_width set_extend get_x1 get_x2 get_y1 get_y2 get_price style_solid style_dotted style_dashed style_arrow_left style_arrow_right style_arrow_both',
    box:'new delete set_left set_right set_top set_bottom set_bgcolor set_border_color set_border_width set_extend set_text get_top get_bottom get_left get_right',
    label:'new delete set_xy set_x set_y set_text set_color set_textcolor set_style set_size style_none style_label_up style_label_down style_label_left style_label_right style_label_center style_circle style_cross style_diamond style_triangleup style_triangledown',
    table:'new cell clear delete cell_set_text cell_set_bgcolor cell_set_text_color', str:'tostring',
    array:'new_box new_int new_float new_bool new_string new_color new_line new_label size get set push pop shift unshift remove clear',
    extend:'none both left right', xloc:'bar_index bar_time', yloc:'price abovebar belowbar', position:'top_left top_center top_right middle_left middle_center middle_right bottom_left bottom_center bottom_right',
    text:'align_left align_center align_right align_top align_bottom', request:'security', barmerge:'gaps_on gaps_off lookahead_on lookahead_off',
    dayofweek:'monday tuesday wednesday thursday friday saturday sunday'
  }).map(([ns, names]) => [ns, new Set(names.split(' '))]));
  const arrayTypes = new Set(['box','int','float','bool','string','color','line','label']);
  function validatePine(source) {
    if (!/^\s*\/\/@version\s*=\s*[56]\s*(?:\r?\n|$)/.test(source) || !/^\s*indicator\s*\(/m.test(source)) throw new Error('A chart study needs //@version=5 or 6 and an indicator() declaration.');
    const lex = /\s+|\/\/[^\n]*|"(?:[^"\\\n]|\\["\\nt])*"|'(?:[^'\\\n]|\\['\\nt])*'|#[\da-fA-F]{8}\b|#[\da-fA-F]{6}\b|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?|[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?|:=|==|!=|<=|>=|[()+\-*/%<>=?:,\[\]]/gy;
    const tokens = [];
    for (let i=0;i<source.length;) {
      lex.lastIndex=i; const m=lex.exec(source); if (!m) throw new Error('This script uses syntax outside chat chart indicators.');
      i=lex.lastIndex; if (!/^\s|^\/\//.test(m[0])) tokens.push(m[0]);
    }
    const locals = new Set();
    // Keep bar offsets numeric, including an indicator’s named period or integer input.
    const periods = new Set();
    for (const line of source.split(/\r?\n/)) {
      const literal = /^\s*(?:const\s+)?(?:int\s+)?([A-Za-z_]\w*)\s*=\s*(?:\d+\s*(?:\/\/.*)?$|input\.int\s*\()/.exec(line);
      if (literal) periods.add(literal[1]);
      const counter = /^\s*for\s+([A-Za-z_]\w*)\s*=/.exec(line);
      if (counter) periods.add(counter[1]);
    }
    for (let i=0;i<tokens.length-1;i++) {
      if (tokens[i+1] === ':=') periods.delete(tokens[i]);
    }
    const id = t => /^[A-Za-z_]\w*$/.test(t);
    const reserved = /^(?:__.*|.*__|prototype|constructor|globalThis|self|window|this|eval|Function|arguments|new|class|function|import|export|return|async|await|postMessage|fetch|importScripts|Object|Array|Reflect)$/;
    for (let i=0;i<tokens.length;i++) {
      const t=tokens[i], next=tokens[i+1];
      if ((t==='array' || t==='array.new') && next==='<') {
        const typed = arrayTypes.has(tokens[i+2]) && tokens[i+3]==='>';
        const declaration = t==='array' && id(tokens[i+4]) && tokens[i+5]==='=';
        const constructor = t==='array.new' && tokens[i+4]==='(';
        if (!typed || !(declaration || constructor)) throw new Error('Use a supported Pine array type and declaration.');
        i+=3;
        continue;
      }
      if (t==='[') {
        const end=tokens.indexOf(']',i+1), parts=tokens.slice(i+1,end);
        if (end<0) throw new Error('Unclosed Pine brackets.');
        // In "var box[] zones = ..." the empty brackets declare an array type.
        if (!parts.length && arrayTypes.has(tokens[i-1]) && id(tokens[end+1]) && tokens[end+2]==='=') continue;
        if (tokens[end+1]==='=' && (i===0 || !['=','(','.'].includes(tokens[i-1])) && parts.every((v,j)=>j%2?v===',':id(v)&&!reserved.test(v))) {
          parts.filter(id).forEach(n=>locals.add(n));
        } else {
          const numeric = token => /^\d+$/.test(token) || periods.has(token);
          const offset = parts.length === 1 && numeric(parts[0]) ||
            parts.length === 3 && numeric(parts[0]) && ['+','-'].includes(parts[1]) && numeric(parts[2]);
          if (!offset) throw new Error('Use a numeric bar offset, such as close[1] or high[length].');
        }
      }
      if (!/^[A-Za-z_]/.test(t)) continue;
      const [ns, member]=t.split('.');
      if (member) { if (!Object.hasOwn(members,ns) || !members[ns].has(member)) throw new Error('Unsupported Pine name '+t+'.'); continue; }
      if (reserved.test(t)) throw new Error('Unsupported Pine name '+t+'.');
      if (next==='=' && !words.has(t)) locals.add(t);
      if (!words.has(t) && !(locals.has(t) && next!=='(')) throw new Error('Unknown Pine name '+t+'.');
    }
  }
  function checkDrawing(result, name, allowQuiet=false, lenient=false) {
    const valid = Number.isFinite;
    if ((result.boxes.length && !result.boxes.some(b => [b.left,b.top,b.right,b.bottom].every(valid))) ||
        (result.lines.length && !result.lines.some(l => [l.x1,l.y1,l.x2,l.y2].every(valid)))) {
      throw new Error(name+' has a drawing with undefined coordinates. Calculate its levels on every bar and draw when they have values.');
    }
    // The study runs, and what it draws cannot be seen. One revision is asked for; the caller may draw this one after all.
    const flat = result.boxes.length && result.boxes.every(b => b.left === b.right) ? 'every box on a single bar, so none has any width. Give a box two different bar indices, such as bar_index - N and bar_index - 1.'
      : result.lines.length && result.lines.every(l => l.x1 === l.x2 && l.y1 === l.y2) ? 'every line from a point to the same point, so none has any length. Give a line two different bar indices.' : '';
    if (flat && !lenient) {
      const error = new Error(name+' draws '+flat);
      error.pineCosmetic = true;
      error.pineNote = (result.boxes.length ? 'Its box has no width' : 'Its line has no length') + ' on these candles, so it cannot be seen yet. Ask for it again, or edit the Pine.';
      throw error;
    }
    const visible = result.series.some(s=>s.values.some(valid)) ||
      ['hlines','fills','marks','backgrounds','lines','boxes','labels','tables'].some(k => result[k]?.length);
    if (!visible && !allowQuiet) throw new Error(name+' produced no visible values on these bars.');
    return visible;
  }
  function pineProblem(error) {
    error.pineDiagnostic = true;
    return error;
  }
  // A request for yesterday's high and low is one whose answer the terminal can read from the candles itself. The
  // slip it guards against: a study that restarts its levels at the day's first bar and lets them run, which draws
  // today's high and low under yesterday's name. The reference is run by the same engine, on the same bars.
  const dayReference = '//@version=6\nindicator("Day reference", overlay=true)\nvar float dayHigh = na\nvar float dayLow = na\nvar float prevHigh = na\nvar float prevLow = na\n' +
    'if timeframe.change("D")\n    prevHigh := dayHigh\n    prevLow := dayLow\n    dayHigh := high\n    dayLow := low\nelse\n    dayHigh := math.max(nz(dayHigh, high), high)\n    dayLow := math.min(nz(dayLow, low), low)\n' +
    'plot(prevHigh)\nplot(prevLow)\nplot(dayHigh)\nplot(dayLow)';
  function asksPreviousDay(text) {
    const words = String(text || '');
    return /\b(?:yesterday|previous day|prior day|prev day)(?:['’]s)?\b|\bpd[hl]\b/i.test(words) && /\b(?:highs?|lows?|range|levels?|pd[hl])\b/i.test(words);
  }
  function drawnLevels(result) {
    const last = values => { for (let i = values.length - 1; i >= 0; i--) if (Number.isFinite(values[i])) return values[i]; };
    return [...result.series.map(s => last(s.values)), ...(result.hlines || []).map(h => h.price ?? h.value ?? h.y),
      ...(result.lines || []).flatMap(l => [l.y1, l.y2]), ...(result.boxes || []).flatMap(b => [b.top, b.bottom]), ...(result.labels || []).map(l => l.y)].filter(Number.isFinite);
  }
  function previousDayIssue(request, levels, reference) {
    if (!asksPreviousDay(request) || !reference) return null;
    const {prevHigh, prevLow, dayHigh, dayLow} = reference;
    if (![prevHigh, prevLow, dayHigh, dayLow].every(Number.isFinite) || (prevHigh === dayHigh && prevLow === dayLow)) return null;
    const has = level => levels.some(v => Math.abs(v - level) <= Math.abs(level) * 1e-9);
    if (has(prevHigh) || has(prevLow) || !(has(dayHigh) || has(dayLow))) return null;
    const error = new Error("The levels drawn for the previous day, " + dayHigh + " and " + dayLow + ", are the current day's running high and low. On these candles the previous completed day's high is " +
      prevHigh + " and its low is " + prevLow + ". Keep the running day's high and low in their own variables, and when timeframe.change(\"D\") is true copy them into the previous-day variables before starting the new day from the current bar.");
    error.pineCosmetic = true;
    error.pineNote = "Check these levels: " + dayHigh + " and " + dayLow + " are today's high and low on these candles. Yesterday's were " + prevHigh + " and " + prevLow + ". Ask for it again, or edit the Pine.";
    return error;
  }
  async function dayLevels(bars, symbol) {
    const run = await pineRunInPage(dayReference, bars, symbol);
    if (!run.ok) return null;
    const [prevHigh, prevLow, dayHigh, dayLow] = run.result.series.map(s => drawnLevels({series:[s]})[0]);
    return {prevHigh, prevLow, dayHigh, dayLow};
  }
  const title = source => /^\s*indicator\s*\(\s*(?:title\s*=\s*)?["']([^"'\n]+)["']/m.exec(source)?.[1] || 'Pine indicator';
  function isLocalSource(source) {
    return source === 'userdata' || source === 'demo';
  }
  function context() {
    const localChart = isLocalSource(state.provider) && $('rail-data').classList.contains('active') && !$('charts').classList.contains('hidden');
    const source = localChart || isLiveSource(state.provider) ? state.provider : isLiveSource(state.lastDataProvider) ? state.lastDataProvider : 'lse';
    return {source, symbol:state.provider === source ? activeGridSymbol() || state.symbol || '' : '', timeframe:state.timeframe};
  }
  async function json(path, init, validatingPine=false) {
    const res=await fetch(path,init), data=await res.json();
    if (!res.ok) {
      const error = new Error(typeof data.detail === 'string' ? data.detail : 'The terminal could not complete the chart request.');
      throw validatingPine && res.status === 400 ? pineProblem(error) : error;
    }
    return data;
  }
  async function resolve(source, raw, baseSymbol) {
    const upper = s=>s.toUpperCase(), exact = (rows,symbol)=>rows.find(r=>upper(r.symbol)===upper(symbol));
    const local = exact(state.provider===source ? state.instruments : [],raw);
    if (local) return local.symbol;
    if(source==='lse' && /^(CME|NASDAQ):/i.test(raw)) {
      const market=raw.slice(0,raw.indexOf(':')).toLowerCase();
      const access=await json('/api/depth/access');
      if(!access.markets?.[market]?.levels?.includes(1)) throw new Error('Your connection does not include '+market.toUpperCase()+' charts.');
      const found=exact(await exchangeBooks.search(raw),raw); if(found)return found.symbol;
    } else if (source==='massive' || source==='databento') {
      const split=raw.indexOf(':'), current=baseSymbol.split(':')[0];
      const qualified=split>0 && (source==='databento'?raw.slice(0,split).includes('.'):raw.slice(0,split).toLowerCase()!=='i');
      const market=qualified?raw.slice(0,split):current, symbol=qualified?raw.slice(split+1):raw;
      if (!market) throw new Error('Choose a dataset in Data providers, then open the chart.');
      const args=new URLSearchParams({market,q:symbol});
      const result=await json('/api/market-data/'+source+'/symbols?'+args);
      const row=exact(result.items||[],symbol);
      if (row) return personalMarkets.registerChart(source,market,row);
    } else {
      const result=await json('/api/instruments?'+new URLSearchParams({provider:source,query:raw,limit:'100'}));
      const found=exact(result,raw) || result.find(r=>r.symbol.replaceAll('/','').toUpperCase()===raw.replaceAll('/','').toUpperCase());
      if (found) return found.symbol;
    }
    throw new Error('No exact match for '+raw+' on '+source+'.');
  }
  // A label at the newest bar lies under the price scale unless the chart has room on its right. The chart's own
  // "Move right" control gives it, once for each chart opened.
  let roomGiven = '';
  function giveRoom(key) {
    if (roomGiven === key || typeof document === 'undefined') return;
    const move = [...document.querySelectorAll('button')].find(b => b.title === 'Move right (newer)' && b.offsetParent);
    if (!move) return;
    roomGiven = key;
    for (let i = 0; i < 3; i++) move.click();
  }
  let opening = false;
  async function showChartSource(source) {
    if (isLocalSource(source)) {
      // Local candles belong to My Data. Markets can be showing its signed-out
      // directory preview even when the underlying candle engine has data.
      if (!$("rail-data").classList.contains("active")) $("rail-data").click();
      await state.providerReady;
      if (state.provider !== source) await switchProvider(source);
      if (!$("rail-data").classList.contains("active")) throw new Error("The chart view changed.");
      $("mydata").classList.add("hidden");
      $("charts").classList.remove("hidden");
    } else {
      if (!$("rail-markets").classList.contains("active") || $("charts").classList.contains("hidden")) $("rail-markets").click();
      if (state.provider !== source) enterLiveSource(source);
      await state.providerReady;
    }
    if (state.provider !== source || $("charts").classList.contains("hidden")) throw new Error("The chart is no longer visible for this source.");
  }
  async function open(plan, base, stillHere=()=>true, layout=null, replaceStudy=null, report=()=>{}, checkOnly=false, {lenient=false, salvage=false, request=''}={}) {
    if(opening) throw new Error('Another chart is opening.');
    opening=true;
    try {
      const {source}=base, requested=plan.target.symbol?.trim() || base.symbol, tf=plan.target.timeframe?.trim() || base.timeframe;
      if(!requested) throw new Error('Choose an instrument or name one in your request.');
      if(source==='lse' && !state.lseConfigured) throw new Error('Connect your LSE key or choose a connected data provider.');
      const offered=state.providers.find(p=>p.name===source);
      if(!offered) throw new Error('Reconnect '+source+' in Connections to open this chart.');
      if(!tfOffered(offered).includes(tf)) throw new Error('The selected source does not offer '+tf+' candles.');
      const python = plan.language === 'python';
      const failed = [];
      const leftOut = (script, issue) => failed.push({title:title(script), issue:String(issue).replace(/\s+/g,' ').trim().slice(0,240), source:script});
      if (!python && salvage) {
        plan = {...plan, scripts:plan.scripts.filter(script => { try { validatePine(script); return true; } catch (err) { leftOut(script, err.message); return false; } })};
        if (!plan.scripts.length) throw pineProblem(new Error(failed[0]?.issue || 'No study in the draft runs on the chart engine.'));
      } else try { if (!python) plan.scripts.forEach(validatePine); } catch (err) { throw pineProblem(err); }
      const checkView = () => {
        if (!stillHere()) throw new Error('Application paused. Open this chart when you’re ready.');
      };
      report('Checking chart data…');
      const symbol=await resolve(source,requested,base.symbol);
      checkView();
      const key=[source,symbol,tf].join('|');
      let prepared = null;
      let bars=!layout && state.candleKey===key ? state.candleData : [];
      if (!bars.length) {
        const indicators=indicatorQuery(layout?.indicators);
        const response=await fetch('/api/candles?'+new URLSearchParams({provider:source,symbol,timeframe:tf,limit:'5000',indicators}));
        const d=await response.clone().json();
        if(!response.ok) throw new Error(typeof d.detail==='string' ? d.detail : 'The source could not load these candles.');
        prepared={key,indicators,response};
        bars=(d.candles||[]).map(([time,open,high,low,close,volume])=>({time,open,high,low,close,volume}));
      }
      if(!bars.length) throw new Error('No candles are available for '+symbol+' at '+tf+'.');
      const conditional = state.indicatorSpecs?.find(spec => spec.bundled && spec.name==='pine_order_blocks');
      let quiet = !python && plan.scripts.length > 0;
      let docs = [], edge = false;
      if (python && plan.scripts.length) {
        checkView();
        report('Checking Python on chart candles…');
        docs = await ChatPython.verify(plan.scripts,bars.slice(-5000),{save:!checkOnly});
      } else {
        const kept = [], levels = [];
        for(const [index, script] of plan.scripts.entries()) {
          checkView();
          report('Checking Pine Script' + (plan.scripts.length > 1 ? ' ' + (index + 1) + ' of ' + plan.scripts.length : '') + '…');
          const run=await pineRunInPage(script,bars.slice(-3000),symbol);
          let issue = run.ok ? null : new Error(title(script)+' · '+run.error);
          if (!issue) try {
            const allowQuiet = !!conditional && conditional.source.trim() === script.trim();
            if (checkDrawing(run.result, title(script), allowQuiet, lenient)) quiet = false;
          } catch (err) { issue = err; }
          if (!issue) { kept.push(script); levels.push(...drawnLevels(run.result)); edge = edge || (run.result.labels || []).some(l => l.x >= run.result.n - 1); }
          else if (salvage) leftOut(script, issue.message);
          else throw pineProblem(issue);
        }
        if (salvage) {
          if (!kept.length) throw pineProblem(new Error(failed[0]?.issue || 'No study in the draft runs on these candles.'));
          plan = {...plan, scripts:kept};
        }
        if (!lenient && kept.length && asksPreviousDay(request)) {
          const wrongDay = previousDayIssue(request, levels, await dayLevels(bars.slice(-3000), symbol));
          if (wrongDay) throw pineProblem(wrongDay);
        }
      }
      checkView();
      if (checkOnly) return {symbol, timeframe:tf, quiet, scripts:plan.scripts, failed};
      report(plan.scripts.length ? 'Applying to chart…' : 'Opening chart…');
      if (!python && plan.scripts.length) docs=(await json('/api/ai/chart-indicators',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({scripts:plan.scripts})},true)).items;
      if(docs.length) await refreshSpecs();
      checkView();
      $('editor').classList.add('hidden');
      await showChartSource(source);
      const grid=window.LSEChart?.layoutStore;
      if(grid && grid.get().layout!=='1x1') grid.setLayout('1x1');
      if (layout) {
        state.activeIndicators=layout.indicators;
        if (Array.from($('chart-type').options).some(o=>o.value===layout.chartType)) {
          $('chart-type').value=layout.chartType;
          state.chartType=layout.chartType;
        }
      }
      state.timeframe=tf; renderTimeframes();
      if (replaceStudy && docs.length && symbol===base.symbol && tf===base.timeframe && !docs.some(d=>d.name===replaceStudy)) {
        state.activeIndicators=state.activeIndicators.filter(i=>i.name!==replaceStudy);
      }
      for(const doc of docs) if(!state.activeIndicators.some(i=>i.name===doc.name)) state.activeIndicators.push({name:doc.name,params:{}});
      renderActiveIndicators();renderIndicatorList();
      if (!layout && state.symbol===symbol && state.candleKey===key && state.candleData.length) {
        if (python && docs.length) await loadChart(); else pushToChart();
      } else await setSymbol(symbol,true,python && docs.length ? null : prepared);
      if(state.candleKey!==key || !state.candleData.length) throw new Error('The requested chart did not finish loading.');
      if (python && docs.some(doc => !state.engineIndicators?.[doc.name])) {
        const result = await ChatPython.preview(plan.scripts,state.candleData);
        checkView();
        for (const doc of docs) if (!result.indicators[doc.name]) throw new Error("The Python study did not produce a chart series.");
        Object.assign(state.engineIndicators,result.indicators);
        pushToChart();
      }
      saveShellState();
      if (edge) giveRoom(key);
      return {symbol,timeframe:tf,quiet,docs,layout:currentLayoutRow(symbol).layout_data,scripts:plan.scripts,failed};
    } finally { opening=false; }
  }
  const builtinWords = [
    ['supertrend', /\bsuper ?trend\b/i], ['vwap', /\bvwap\b|volume[- ]weighted average price/i], ['bollinger', /\bbollinger(?:\s+bands?)?\b|\bbbands?\b/i],
    ['rsi', /\brsi\b|relative strength index/i], ['macd', /\bmacd\b/i], ['ema', /\bemas?\b|exponential moving averages?/i],
    ['hma', /\bhma\b|hull moving average/i], ['wma', /\bwma\b|(?<!volume[- ])weighted moving average/i],
    ['sma', /\bsmas?\b|simple moving averages?|(?<!exponential |weighted |hull )\bmoving averages?\b/i], ['atr', /\batr\b|average true range/i],
    ['adx', /\badx\b/i], ['stochastic', /\bstoch(?:astic)?\b/i], ['ichimoku', /\bichimoku\b/i], ['donchian', /\bdonchian(?:\s+channels?)?\b/i],
    ['keltner', /\bkeltner(?:\s+channels?)?\b/i], ['pivots', /\bpivots?\b/i], ['psar', /\bparabolic\b|\bp?sar\b/i], ['obv', /\bobv\b|on[- ]balance volume/i],
    ['cci', /\bcci\b/i], ['mfi', /\bmfi\b|money flow index/i], ['willr', /williams\s*%?\s*r\b/i], ['zigzag', /\bzig ?zag\b/i],
  ];
  function builtinFor(text, specs = []) {
    const words = String(text || ''), found = [];
    for (const [name, pattern] of builtinWords) {
      const spec = specs.find(s => s.name === name && !s.kind), hit = pattern.exec(words);
      if (!spec || !hit || found.length === 3) continue;
      // "EMA 50", "RSI(14)", "the 50 EMA", "50-day SMA": a period beside the name is its length.
      const after = /^\s*\(?\s*(\d{1,3})\b/.exec(words.slice(hit.index + hit[0].length))?.[1];
      const before = /(\d{1,3})(?:[- ]?(?:period|day|bar)s?)?\s+$/i.exec(words.slice(0, hit.index))?.[1];
      const range = spec.params?.length, n = Number(after || before);
      found.push({name, title:spec.title, params:range && n >= range.min && n <= range.max ? {length:n} : {}});
    }
    return found;
  }
  async function saveLayout(layout) {
    const {id} = await json('/api/ai/chart-links', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(layout)});
    return id;
  }
  function linkUrl(id) {
    if (!/^[a-f0-9]{64}$/.test(id)) throw new Error('Invalid saved chart link.');
    if (window.lseShell?.chartLinks) return window.lseShell.chartLinks.scheme + '://chart/' + id;
    return location.origin + location.pathname + '#chart/' + id;
  }
  const restoreKey = 'lse-terminal:last-restored-chart';
  let lastRestored;
  try { lastRestored = JSON.parse(localStorage.getItem(restoreKey)); } catch { /* storage unavailable */ }
  function restoredStudyName(linkId, index) {
    return linkId && lastRestored?.id === linkId ? lastRestored.names?.[index] : undefined;
  }
  async function restore(id) {
    if (!/^[a-f0-9]{64}$/.test(id)) throw new Error('Invalid saved chart link.');
    const saved = await json('/api/ai/chart-links/' + id + '/restore', {method:'POST'});
    await refreshSpecs();
    const base = {source:saved.provider, symbol:saved.symbol, timeframe:saved.timeframe};
    const opened = await open({target:{},scripts:[]}, base, () => true, {indicators:saved.studies, chartType:saved.chartType});
    // The server returns restored IDs in snapshot row order, including any
    // IDs assigned to recover the saved Pine source over a subsequent edit.
    lastRestored = {id,names:saved.studies.map(study=>study.name)};
    try { localStorage.setItem(restoreKey,JSON.stringify(lastRestored)); } catch { /* storage unavailable */ }
    document.dispatchEvent(new Event('terminal-chart-restore'));
    return opened;
  }
  function card(plan, base, result, launch, standardOrderBlocks) {
    const python = plan.language === 'python';
    const label = python ? 'Python' : 'Pine';
    const studyTitle = python ? ChatPython.title : title;
    const b=document.createElement('div');b.className='air-chart-card';
    const heading=document.createElement('div');heading.className='air-chart-heading';b.append(heading);
    const head=document.createElement('strong');
    head.textContent=[plan.target.symbol||base.symbol,plan.target.timeframe||base.timeframe].filter(Boolean).join(' · ') || 'Market chart';
    heading.append(head);
    const note=document.createElement('div');note.setAttribute('role','status');
    const applied = result?.onChart && !result.busy && !result.error;
    if (applied) {
      note.className='air-chart-applied';note.textContent='✓ On chart';heading.append(note);
    } else if (result?.busy || (result?.message && !result.layout) || result?.error) {
      note.textContent=result.pineDiagnostic ? 'This saved study needs verification.' : result.stage || result.message || 'Opening chart…';b.append(note);
    }
    if (result?.description) {
      const description=document.createElement('div');description.textContent=result.description;b.append(description);
    }
    if (plan.scripts.length) {
      const caption=document.createElement('div');
      caption.textContent=plan.scripts.length===1 ? studyTitle(plan.scripts[0]) : plan.scripts.length+' indicators';
      b.append(caption);
    }
    for (const item of result?.leftOut || []) {
      const row=document.createElement('div');row.className='air-chart-leftout';
      const edit=document.createElement('button');edit.type='button';edit.textContent='Edit draft';
      edit.setAttribute('aria-label','Edit the draft of '+item.title);
      edit.onclick=()=>openChartDraft(item.source,python);
      row.append('Not drawn: '+item.title+'. '+item.issue+' ',edit);
      b.append(row);
    }
    const actions=document.createElement('div');actions.className='air-chart-actions';b.append(actions);
    if (!applied && !result?.busy && !result?.draft) {
      const action=document.createElement('button');action.type='button';
      action.textContent=result?.layout ? 'Reopen chart' : 'Open chart';action.onclick=launch;actions.append(action);
    }
    if (result?.standardOrderBlocks && standardOrderBlocks) {
      const button=document.createElement('button');button.type='button';button.textContent='Apply standard order blocks';
      button.onclick=standardOrderBlocks;actions.append(button);
    }
    if(result?.layout){
      const copy=document.createElement('button');
      copy.type='button'; copy.textContent='Copy chart link'; copy.title='Reopen this chart and its studies on this device';
      copy.onclick=async () => {
        copy.disabled=true;
        try {
          const url = linkUrl(result.linkId || await saveLayout(result.layout));
          try {
            await navigator.clipboard.writeText(url);
            copy.textContent='Link copied';
          } catch {
            const field=b.querySelector('input') || document.createElement('input');
            field.readOnly=true;field.value=url;field.setAttribute('aria-label','Chart link');
            copy.after(field);field.focus();field.select();
            copy.textContent='Select chart link';
          }
        } catch(err) {
          copy.textContent='Try saving link again'; copy.title=err.message || 'Could not save the chart link.';
        } finally {copy.disabled=false;}
      };
      actions.append(copy);
    }
    if (plan.scripts.length) {
      const details=document.createElement('details'), summary=document.createElement('summary');
      summary.textContent=label+' source';
      const pre=document.createElement('pre'), edit=document.createElement('button'), copy=document.createElement('button');
      details.append(summary,pre,copy);
      edit.type='button';edit.textContent=python ? 'Edit Python' : 'Edit Pine Script';
      copy.type='button';copy.textContent='Copy source';
      const show = index => {
        const script=plan.scripts[index], file=result?.docs?.[index]?.file;
        if (python) pre.innerHTML=pyTokenHTML(script); else paintPine(pre,script);
        edit.hidden=!file && !result?.draft && !python;
        edit.setAttribute('aria-label',edit.textContent+' for '+studyTitle(script));
        edit.onclick=file ? ()=>openEditor(file) : ()=>openChartDraft(script,python,result?.docs?.[index]?.name);
        copy.textContent='Copy source';
        copy.onclick=async () => {
          try { await navigator.clipboard.writeText(script); copy.textContent='Copied'; }
          catch { const range=document.createRange();range.selectNodeContents(pre);const selection=getSelection();
            selection.removeAllRanges();selection.addRange(range);copy.textContent='Source selected'; }
        };
      };
      if (plan.scripts.length>1) {
        const select=document.createElement('select');
        select.setAttribute('aria-label','Choose indicator');
        plan.scripts.forEach((script,i)=>select.add(new Option(studyTitle(script),String(i))));
        select.onchange=()=>show(select.selectedIndex);b.insertBefore(select,actions);
      }
      actions.prepend(edit);show(0);
      b.append(details);
    }
    return b;
  }
  const languageGuide = Object.entries(members).map(([namespace, names]) => namespace + ": " + [...names].join(", ")).join("\n");
  return {instruction:instruction + "\nSupported Pine members by namespace:\n" + languageGuide,offer,intent,builtinFor,asksPreviousDay,previousDayIssue,drawnLevels,orderMapRequest,aboutBook,revision,onCurrentChart,requestedCount,maxStudies,previewOnly,livePreview,chartAnswer,parse,validatePine,checkDrawing,context,open,card,saveLayout,restore,restoredStudyName,linkUrl,sourceReply,paintPine,pineHTML};
})();
if(typeof module==='object' && module.exports)module.exports=ChatCharts;
