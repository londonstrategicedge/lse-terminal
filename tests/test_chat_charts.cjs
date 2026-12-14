const {test}=require('node:test');
const assert=require('node:assert/strict');
const charts=require('../lse_terminal/ui/static/chat-charts.js');
const ema='//@version=6\nindicator("EMA 20", overlay = true)\nplot(ta.ema(close, 20), color=color.teal)';
const rsi='//@version=6\nindicator("RSI 14", overlay=false)\nr = ta.rsi(close, 14)\nplot(r)\nhline(70, "Upper", linestyle=hline.style_dashed)';
test('completed chart replies retain prose and independent plots',()=>{
 const m='Here it is.\n```lse-chart\n{"symbol":"EUR/USD","timeframe":"15m"}\n```\n```pine\n'+ema+'\n```\n```pine\n'+rsi+'\n```';
 const p=charts.parse(m);assert.equal(p.prose,'Here it is.');assert.equal(p.target.symbol,'EUR/USD');assert.deepEqual(p.scripts,[ema,rsi]);p.scripts.forEach(charts.validatePine);
 assert.throws(()=>charts.parse(m.slice(0,-3)));assert.equal(charts.parse('```python\nprint(1)\n```'),null);
 assert.throws(()=>charts.parse('```lse-chart\n{"symbol":42}\n```'));
});
test('explicit chart requests, questions and strategy tasks stay distinct',()=>{
 assert.equal(charts.intent('Open EUR/USD on 15m with EMA 20 and RSI 14','auto'),true);
 assert.equal(charts.intent('What is an RSI indicator?','auto'),false);
 assert.equal(charts.intent('Build and backtest an EMA crossover','auto'),false);
 // a strategy or a backtest asked for with its trades shown on the chart is still a backtest (2026-12-04)
 assert.equal(charts.intent('Write a strategy that buys AAPL when the 14 period RSI on 1h bars drops below 30 and sells when it rises above 55, backtest it over the last year, and show me the trades on the chart.','auto'),false);
 assert.equal(charts.intent('Backtest a 20/50 EMA cross on EUR/USD and then plot the entries on the chart','auto'),false);
 // a tool of the person's to make or run is the assistant's work with its tools, not a chart script
 assert.equal(charts.intent('Make me a tool called week_change that gives the last close and the change over the last five sessions','auto'),false);
 assert.equal(charts.intent("Make a tool that lists the week's biggest gaps",'auto'),false);
 assert.equal(charts.intent('Run my tool movers and show me the volume','auto'),false);
 // a pack of the person's things, or a tool of theirs named, is the assistant's work too
 assert.equal(charts.intent('Put my gap_scan tool and my market-brief skill into one pack called Gap kit so I can send it to a friend','auto'),false);
 assert.equal(charts.intent('Export my tools and my dashboard so I can share them','auto'),false);
 assert.equal(charts.intent('Show me the biggest gaps on the chart','auto'),true);
 // the same words with nothing of a strategy in them are a chart request
 assert.equal(charts.intent('Mark where the 14 period RSI drops below 30 and show me those bars on the chart','auto'),true);
 assert.equal(charts.intent('Draw the 20 EMA on the chart','chart'),true);
 assert.equal(charts.intent('Overlay these lines','chart'),true);
});
test('live order maps use exchange depth and leave ordinary chart requests alone', () => {
 const request = 'Code me an order map indicator I can plug into the screen to watch it go';
 assert.deepEqual(charts.orderMapRequest(request,'auto'), {symbol:'',preview:false});
 assert.deepEqual(charts.orderMapRequest('Show the order book heatmap on CME:NQZ6','chart'), {symbol:'CME:NQZ6',preview:false});
 assert.deepEqual(charts.orderMapRequest('Show me orders at each price for NVDA','auto'), {symbol:'NVDA',preview:false});
 for (const text of ['Explain the order map', 'Do not open the order map', 'Make an order block indicator', 'Show my orders']) {
   assert.equal(charts.orderMapRequest(text,'auto'),null);
 }
 assert.equal(charts.orderMapRequest(request,'backtest'),null);
});
test('a numeric Pine for loop can read the bars at its counter', () => {
 const study = '//@version=6\nindicator("Rolling sum")\nn = input.int(3)\nfloat total = 0.0\n' +
   'for i = 0 to n - 1 by 1\n    total += close[i]\nplot(total)';
 assert.doesNotThrow(() => charts.validatePine(study));
 assert.throws(() => charts.validatePine(study.replace('close[i]', 'close[unbound]')));
});
test('series, ranges and declared inputs are eligible',()=>{
 charts.validatePine('//@version=5\nindicator("Range")\nn=input.int(20, minval=1)\n[centre,upper,lower]=ta.bb(close,n,2)\nplot(upper-close[1])');
 charts.validatePine('//@version=6\nindicator("Range")\nlookback=20\nlength=input.int(12)\nplot(bar_index[lookback] + high[length-1])');
 assert.throws(()=>charts.validatePine('//@version=6\nindicator("Range")\nname="close"\nplot(high[name])'));
 assert.throws(()=>charts.validatePine('//@version=6\nindicator("Name")\nplot(not_a_source())'));
 assert.throws(()=>charts.validatePine('//@version=6\nstrategy("Backtest")\nplot(close)'));
});

test('a Pine-only follow-up can attach to the explicitly named current chart',()=>{
 assert.equal(charts.onCurrentChart('Add Bollinger Bands and MACD on my current chart.'),true);
 assert.equal(charts.onCurrentChart('Open EUR/USD with an EMA'),false);
 assert.equal(charts.onCurrentChart('Show EUR/USD on my current chart'),false);
 assert.equal(charts.onCurrentChart('Add RSI to this chart and switch to 5m'),false);
});

test('visual requests in Auto include custom drawings and preserve ordinary questions', () => {
  for (const request of ["Mark yesterday's high", "Shade the London session", "Build me an unusual volume indicator",
     "Can you box the last 20 candles?", "I'd like a breakout indicator", "Explain RSI and then plot an RSI pane."]) {
    assert.ok(charts.intent(request, 'auto'), request);
  }
  for (const request of ['How can I draw support levels?', 'Explain how to make a table', 'Do not plot this EMA',
      'Build and backtest a breakout strategy', 'Show me my positions', 'Change my account label']) {
    assert.equal(charts.intent(request, 'auto'), false, request);
  }
  assert.equal(charts.intent('Shade the London session','explain'), false);
  assert.equal(charts.onCurrentChart("Mark yesterday's high"), true);
  assert.equal(charts.onCurrentChart('Mark the opening range on AAPL'), false);
});
test('drawing functions, session times and a corner table are supported Pine', () => {
  charts.validatePine('//@version=6\nindicator("Range", overlay=true, max_labels_count=25)\n' +
    'inSession = not na(time(timeframe.period, "0800-1630", "Europe/London"))\nbgcolor(inSession ? color.new(color.blue, 90) : na)\n'+
    'if barstate.islast\n    line.new(bar_index - 10, high, bar_index, high, extend=extend.right)\n    label.new(bar_index, high, "High", style=label.style_label_down)\n'+
    '    box.new(bar_index - 10, high, bar_index, low, border_color=color.teal)\nvar table stats=table.new(position.top_right,2,1)\n'+
    'if barstate.islast\n    table.cell(stats,0,0,str.tostring(close,format.mintick))');
});
test('a range needs real coordinates even when its table is visible',()=>{
 const visual = {series:[],lines:[],boxes:[{left:0,top:101,right:20,bottom:99}],tables:[{}]};
 charts.checkDrawing(visual,'Range');
 visual.boxes[0].top=NaN;
 assert.throws(()=>charts.checkDrawing(visual,'Range'),/undefined coordinates/);
});
test('follow-up edits only identify a specific previous study', () => {
  const a={name:'a',title:'Opening Range'}, b={name:'b',title:'RSI'};
  assert.equal(charts.revision('Make that box teal',[a]),a);
  assert.equal(charts.revision('Change Opening Range to orange',[a,b]),a);
  assert.equal(charts.revision('Make it teal',[a,b]),null);
  assert.equal(charts.revision('Box the last 20 bars. Make this a separate indicator.',[a]),null);
  assert.equal(charts.revision('Make me a volume oscillator on this chart',[a]),null);
  assert.equal(charts.revision('Make a new opening range indicator',[a]),null);
});

test('a Pine table retains the decimals present in market prices when tick metadata is absent',async()=>{
 const fs=require('node:fs'), vm=require('node:vm');
 const worker={};
 vm.runInNewContext(fs.readFileSync(require.resolve('../lse_terminal/ui/static/pine/pine-worker.js'),'utf8'),worker);
 const chart={barMs:60000,t:[0,60000],o:[1.08519,1.09213],h:[1.08519,1.09213],l:[1.08519,1.09213],c:[1.08519,1.09213],v:[1,2],symbol:{ticker:'EURUSD'}};
 const info=await worker.makeProvider(chart).provider.getSymbolInfo();
 assert.ok(Math.abs(info.mintick-0.00001)<1e-15);
 chart.symbol.mintick=0.25;
 assert.equal((await worker.makeProvider(chart).provider.getSymbolInfo()).mintick,0.25);
});

test('partial Pine is readable before a closing fence without revealing other blocks', () => {
 const stream='Private preamble\n```lse-chart\n{}\n```\n<think>\n```pine\n//@version=6\nprivate note\n```\n</think>\n~~~pine\n'+ema+'\n~~~\n```pinescript\n'+rsi;
 assert.deepEqual(charts.livePreview(stream).map(s=>s.trimEnd()),[ema,rsi]);
 assert.ok(!charts.chartAnswer(stream).includes('private note'));
 assert.deepEqual(charts.parse('<think>\n```pine\n'+rsi+'\n```\n</think>\n```pine\n'+ema+'\n```').scripts,[ema]);
 assert.equal(charts.livePreview('```pine\n//@version=6\nplot(')[0].trimEnd(),'//@version=6\nplot(');
 assert.deepEqual(charts.livePreview('```pine\njust prose\n```'),[]);
});
test('explicit counts, period lengths, current chart and code-only requests', () => {
 assert.equal(charts.requestedCount('Add 10 RSI indicators onto my chart'),10);
 assert.equal(charts.requestedCount('Create three separate EMA studies'),3);
 assert.equal(charts.requestedCount('Add one 10-period RSI indicator'),1);
 assert.equal(charts.requestedCount('Add 10 14-period RSI indicators'),10);
 assert.equal(charts.requestedCount('Create three separate 20-day moving average studies'),3);
 assert.equal(charts.requestedCount('Add a 10-period RSI indicator'),0);
 assert.equal(charts.requestedCount('Add 10 period RSI indicators'),0);
 assert.equal(charts.onCurrentChart('Add RSI onto my chart'), true);
 assert.equal(charts.onCurrentChart('Show RSI for AAPL on my chart', 'TSM'), false);
 assert.equal(charts.previewOnly('Write the code only for an indicator'),true);
 assert.equal(charts.previewOnly('Create an indicator, but do not add it'),true);
 assert.equal(charts.previewOnly('Add 10 RSI indicators onto my chart'),false);
 const blocks=Array.from({length:charts.maxStudies+1},(_,i)=>'```pine\n'+ema.replace('EMA 20','EMA '+i)+'\n```');
 assert.equal(charts.parse(blocks.slice(0,10).join('\n')).scripts.length,10);
 assert.throws(()=>charts.parse(blocks.join('\n')), /16 indicators/);
});

test('a streamed Pine token gains its colour without changing the source',()=>{
 const source='if high >= 2.5\n    box.new(1, high, 2, low, bgcolor=#159C89) // <zone>\nname = "a & b"';
 const html=charts.pineHTML(source);
 for(const token of ['hl-kc','hl-n','hl-v','hl-f','hl-c','hl-s']) assert.ok(html.includes(token), token);
 assert.ok(html.includes('&lt;zone&gt;') && html.includes('&amp;'));
 const plain=html.replace(/<\/?span\b[^>]*>/g,'').replaceAll('&lt;','<').replaceAll('&gt;','>').replaceAll('&amp;','&');
 assert.equal(plain,source);
 assert.match(charts.pineHTML('"unfinished'), /class="hl-s"/);
});

test('saved and partial chart sources preserve their language, target and source fences',()=>{
 const source='//@version=6\nindicator("A")\n// code fence in a note\n```\nplot(close)';
 const reply=charts.sourceReply([source],{symbol:'CME:NQZ6'},'');
 assert.deepEqual(charts.parse(reply).scripts,[source]);
 assert.equal(charts.parse(reply).target.symbol,'CME:NQZ6');
 const draft='def example(df):\n    return df.close.rolling(3).mean()';
 const pyReply=charts.sourceReply([draft],{},'','python');
 assert.deepEqual(charts.parse(pyReply,'python').scripts,[draft]);
 assert.deepEqual(charts.parse(pyReply).scripts,[]);
 assert.deepEqual(charts.livePreview(pyReply.slice(0,-4),'python').map(s=>s.trimEnd()),[draft]);
 assert.throws(()=>charts.parse(pyReply.slice(0,-4),'python'),/incomplete/);
});
test('work on the open Level 3 book is the model’s, and only a plain request to open it is the page’s', () => {
 const owner = 'Find the biggest one-second mid-price move in the Level 3 session I have open. Replay the five seconds on either side. Did trades clear the best quote, did resting orders get pulled, or did a new order improve the price? Show me the book before and after, and mark the decisive events with their timestamps and sizes.';
 assert.equal(charts.orderMapRequest(owner,'auto'),null);
 for (const text of ['Show me which resting orders were pulled in the last minute and count them', 'Resting orders look thin. Show me the chart of NVDA',
   'Find the largest resting order and show it', 'Open the depth map and tell me how many orders rest at the best bid', 'Did the level 3 orders at 27,040 get pulled? Show me',
   'Compare the resting orders on both sides and show the imbalance']) assert.equal(charts.orderMapRequest(text,'auto'),null,text);
 // His words are also a drawing by the chart's rule ("mark the decisive events"); with a Level 3 book open the chat
 // asks aboutBook first and sends them as an ordinary turn.
 assert.equal(charts.intent(owner,'auto'),true);
 assert.equal(charts.aboutBook(owner),true);
 for (const text of ['Did the best bid get pulled', 'what is the mid-price doing', 'Show the order flow', 'L3 queue at 27,040'])
   assert.equal(charts.aboutBook(text),true,text);
 for (const text of ['Draw the 20 EMA and mark the crossovers', 'Mark the previous day high and low', 'Book me a chart of NVDA with RSI', 'Plot my orders'])
   assert.equal(charts.aboutBook(text),false,text);
 for (const [text,symbol] of [['Open the Level 3 orders for MNQZ6','MNQZ6'], ['show me the depth map',''], ['Please open the order map on CME:ESZ6','CME:ESZ6'],
   ['I want to watch the resting orders on NQZ6','NQZ6'], ['Open the chart. Then show the level 3 order book for AAPL','AAPL']])
   assert.deepEqual(charts.orderMapRequest(text,'auto'),{symbol,preview:false},text);
});
