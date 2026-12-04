const test = require("node:test");
const assert = require("node:assert/strict");
const {describe} = require("../lse_terminal/ui/static/model-usage.js");
test("monthly plan breakdown excludes purchased credits and respects the reset instant",()=>{
  const account = {name:"Standard",plan:"global:standard",left:749.2,bought:100,
    allowance:{kind:"monthly",of:750,left:649.2,again:"2026-07-01T00:00:00Z"}};
  const v=describe(account,"en-GB","Europe/London");
  assert.equal(v.allowanceLabel,"649.2 of 750");
  assert.equal(v.total,"749.2");assert.equal(v.topup,"100");assert.equal(v.upgrade,true);
  assert.match(v.reset,/1 Jul 2026/);assert.match(v.reset,/01:00/);
});
test("daily refill can be partial even when no plan credits are left",()=>{
  const v=describe({left:3,name:"Free",bought:3,allowance:{kind:"daily",of:15,left:0,a_day:5,again:"2026-12-03T00:00:00Z"}});
  assert.equal(v.allowanceLabel,"0 of 15");assert.equal(v.resetLabel,"Next refill");assert.match(v.rule,/5 credits daily, capped at 15/);
});
test("unlimited has no reset and no finite allowance",()=>{
  const v=describe({left:null,bought:0,allowance:{kind:"unlimited",of:-1,left:null,again:null}});
  assert.equal(v.total,"Unlimited");assert.equal(v.allowanceLabel,null);assert.equal(v.again,null);assert.equal(v.upgrade,false);
});
test("unknown balance and incomplete schedules are distinct from zero",()=>{
  assert.equal(describe({}),null);assert.equal(describe(null),null);
  const v=describe({left:0,allowance:{kind:"monthly",again:"bad"}});
  assert.equal(v.total,"0");assert.equal(v.reset,"Schedule unavailable");assert.equal(v.topup,null);assert.equal(v.allowanceLabel,null);
});
