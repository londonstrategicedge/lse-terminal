const {test}=require('node:test');
const assert=require('node:assert/strict');
const charts=require('../lse_terminal/ui/static/chat-charts.js');

const specs=[
 {name:'ema',title:'Exponential Moving Average',params:{length:{type:'int',default:50,min:1,max:500}}},
 {name:'sma',title:'Simple Moving Average',params:{length:{type:'int',default:20,min:1,max:500}}},
 {name:'wma',title:'Weighted Moving Average',params:{length:{type:'int',default:20,min:1,max:500}}},
 {name:'rsi',title:'RSI',params:{length:{type:'int',default:14,min:2,max:500}}},
 {name:'bollinger',title:'Bollinger Bands',params:{length:{type:'int',default:20,min:2,max:500}}},
 {name:'vwap',title:'VWAP',params:{}},{name:'supertrend',title:'SuperTrend',params:{}},
 {name:'pine_rsi_bands',title:'RSI bands',kind:'pine',params:{}},
];
const names=text=>charts.builtinFor(text,specs).map(b=>b.name+(b.params.length?':'+b.params.length:''));

test('a message that is only the name of a study asks for it on the chart',()=>{
 for (const text of ['supertrend','RSI 14','the 50 ema','bollinger bands 20 2','MACD indicator','vwap.','Stochastic RSI','Williams %R'])
   assert.equal(charts.intent(text,'auto'),true,text);
 for (const text of ['rsi?','What is an RSI?','supertrend strategy backtest','hello','ema crossover returns since 2015'])
   assert.equal(charts.intent(text,'auto'),false,text);
 assert.equal(charts.intent('supertrend','backtest'),false);
});

test('the terminal finds its own study for the name a request uses, with the period beside it',()=>{
 assert.deepEqual(names("Mark yesterday's high and low and add VWAP"),['vwap']);
 assert.deepEqual(names('the 50 EMA'),['ema:50']);
 assert.deepEqual(names('RSI(14) in its own pane'),['rsi:14']);
 assert.deepEqual(names('exponential moving average 21'),['ema:21']);
 assert.deepEqual(names('a 200-day SMA and Bollinger Bands 20, 2'),['bollinger:20','sma:200']);
 assert.deepEqual(names('add a moving average'),['sma']);
 assert.deepEqual(names('supertrend'),['supertrend']);
 // a period outside the study's range is left to its default
 assert.deepEqual(names('EMA 900'),['ema']);
 // no built-in of that name, and a name that only looks like one
 assert.deepEqual(names('draw the gamma exposure levels'),[]);
 assert.deepEqual(names('volume-weighted moving average'),[]);
 // a Pine study that ships with the terminal is not an engine built-in
 assert.deepEqual(charts.builtinFor('rsi bands',[specs.at(-1)]),[]);
 assert.equal(charts.builtinFor('ema sma wma rsi vwap supertrend',specs).length,3);
});

test('a study whose boxes have no width is reported once and can still be drawn',()=>{
 const flat={series:[],lines:[],labels:[],boxes:[{left:99,right:99,top:2,bottom:1}]};
 assert.throws(()=>charts.checkDrawing(flat,'Range'),error=>error.pineCosmetic===true && /none has any width/.test(error.message) && /cannot be seen yet/.test(error.pineNote));
 assert.equal(charts.checkDrawing(flat,'Range',false,true),true);
 // one box with a width is enough: a box that starts on the newest bar has none yet
 assert.equal(charts.checkDrawing({...flat,boxes:[...flat.boxes,{left:80,right:99,top:2,bottom:1}]},'Range'),true);
 const point={series:[],boxes:[],labels:[],lines:[{x1:5,y1:1,x2:5,y2:1}]};
 assert.throws(()=>charts.checkDrawing(point,'Level'),error=>error.pineCosmetic===true && /none has any length/.test(error.message));
 // a vertical line has a length
 assert.equal(charts.checkDrawing({...point,lines:[{x1:5,y1:1,x2:5,y2:2}]},'Level'),true);
 // undefined coordinates are still an error of their own, and never drawn
 assert.throws(()=>charts.checkDrawing({series:[],lines:[],boxes:[{left:0,right:5,top:NaN,bottom:1}]},'Range',false,true),/undefined coordinates/);
});

test('the chart instruction asks for a study, never for a question alone',()=>{
 assert.match(charts.instruction,/Always return a study/);
 assert.doesNotMatch(charts.instruction,/ask a short question/);
 // every name the instruction tells the model to use is one the chart engine accepts
 charts.validatePine('//@version=6\nindicator("Since 14:30", overlay=true)\nopenAt = hour(time, "UTC") == 14 and minute(time, "UTC") == 30\nvar float level = na\nif openAt\n    level := open\nplot(na(level) ? na : level)\nif barstate.islast\n    label.new(bar_index, close, "Now", style=label.style_label_right)');
});

test("today's running high and low drawn as yesterday's are told apart from the candles' own",()=>{
 const day={prevHigh:60751.04,prevLow:58800,dayHigh:59639.82,dayLow:50855.01};
 const request="Mark yesterday's high and low and add VWAP";
 const wrong=charts.previousDayIssue(request,[59639.82,50855.01,53890.2],day);
 assert.equal(wrong.pineCosmetic,true);
 assert.match(wrong.message,/previous completed day's high is 60751\.04 and its low is 58800/);
 assert.match(wrong.pineNote,/Yesterday's were 60751\.04 and 58800/);
 // the right levels, both days drawn together, and levels of another reading of the day are left alone
 assert.equal(charts.previousDayIssue(request,[60751.04,58800,53890.2],day),null);
 assert.equal(charts.previousDayIssue(request,[60751.04,58800,59639.82,50855.01],day),null);
 assert.equal(charts.previousDayIssue(request,[153.43,149.23],day),null);
 // a request that does not ask for the previous day, and a first day with nothing before it
 assert.equal(charts.previousDayIssue('Add a VWAP',[59639.82,50855.01],day),null);
 assert.equal(charts.previousDayIssue(request,[59639.82],{...day,prevHigh:NaN}),null);
 for (const text of ['PDH and PDL','the prior day range',"previous day's levels","yesterday’s low"]) assert.equal(charts.asksPreviousDay(text),true,text);
 for (const text of ['yesterday was volatile','the high of the day','add RSI']) assert.equal(charts.asksPreviousDay(text),false,text);
});

test('the levels a study draws are read from its plots, lines, boxes and labels',()=>{
 const levels=charts.drawnLevels({series:[{values:[NaN,1,2,NaN]},{values:[NaN]}],hlines:[{price:70}],lines:[{y1:3,y2:4}],boxes:[{top:6,bottom:5}],labels:[{y:7},{y:NaN}]});
 assert.deepEqual(levels,[2,70,3,4,6,5,7]);
});
