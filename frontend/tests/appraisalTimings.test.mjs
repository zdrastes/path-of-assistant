import test from "node:test";
import assert from "node:assert/strict";
import {afterVisiblePaint, newerCard, priceForDisplay, recordTiming, timingStart} from "../src/lib/appraisalTimings.ts";

test("archive revision cannot overwrite a market result or a later copy", () => {
  const first = {sale:{journal_id:"a",revision:1,prediction:{median:5}}};
  const live = {sale:{journal_id:"a",revision:2,market:{plans:{market:{amount:12,currency:"exalted"}}}}};
  assert.equal(newerCard(live, first), live);
  assert.equal(newerCard(first, live), live);
  const next = {sale:{journal_id:"b"}};
  assert.equal(newerCard(next, live, true), next);
  assert.equal(priceForDisplay({...first.sale,price_reason:{local:true},market:{price:{median:99,currency:"exalted"}}},true).amount,5);
});

test("a useful price always has a positive amount, currency and source", () => {
  const market = {plans:{market:{amount:4,currency:"divine"}}};
  for (const sale of [{}, {market:{quick_sale:{amount:3,currency:" "}}},
    {prediction:{median:Infinity}}, {scout:{ex:0}}, {market:{price:{median:-1,currency:"ex"}}}])
    assert.equal(priceForDisplay(sale, true), undefined);
  assert.deepEqual(priceForDisplay({prediction:{median:2}}, true),
    {amount:2,currency:"ex",source:"Локальный прогноз",refined:false});
  assert.equal(priceForDisplay({scout:{ex:2}}, true).source, "POE2 Scout");
  assert.equal(priceForDisplay({market,rates_pending:true}, false).refined, false);
  assert.equal(priceForDisplay({market,refining:true}, false).refined, false);
  assert.deepEqual(priceForDisplay({market,prediction:{median:1}}, false),
    {amount:4,currency:"divine",source:"Listings",refined:true});
  assert.equal(priceForDisplay({market:{...market,saved_age:0}}, false).source,"Saved listings");
});

test("a disputed listing sample is not a visible single-price appraisal", () => {
  const market = {price:{median:352.36,currency:"exalted"},reference_issue:"lower_quotes",
    lower_quotes:{currency:"chaos",min:5,max:10,count:2},plans:{}};
  assert.equal(priceForDisplay({market}, true), undefined);
  assert.equal(priceForDisplay({market,prediction:{median:352.36,from_live:true}}, true), undefined);
  assert.equal(priceForDisplay({market:{...market,reference_issue:"missing_rates"}}, true), undefined);
  assert.equal(priceForDisplay({market,prediction:{median:80},price_reason:{local:true}}, true).amount,80);
});

test("native-only telemetry excludes clipboard data, stale replay and repeated stages", () => {
  const t = {id:"a".repeat(32),key:"alt_q",cache:"cold",started_ms:Date.now()};
  const sent = [];
  globalThis.fetch = async (url, opts) => {
    assert.equal(url, "/api/overlay/timings");
    sent.push(JSON.parse(opts.body));
  };
  globalThis.location = {search:""};
  assert.deepEqual(timingStart({...t,item:"private"}),t);
  recordTiming(t,"first");
  assert.equal(sent.length,0);
  location.search = "?native=1";
  recordTiming({...t,started_ms:Date.now()-400000},"first");
  recordTiming({...t,item:"private"},"first");
  recordTiming(t,"first");
  recordTiming(t,"final","market_limit");
  recordTiming(t,"cancelled");
  assert.deepEqual(sent.map(e=>e.stage),["first","final"]);
  assert.equal(sent[1].reason,"market_limit");
  assert.equal(JSON.stringify(sent).includes("private"),false);
});

test("wait for a visible frame and discard hidden, stale or unmounted content", () => {
  let intersection, frame, count=0;
  const node={isConnected:true};
  globalThis.document=Object.assign(new EventTarget(),{hidden:true});
  globalThis.IntersectionObserver=class {
    constructor(cb){intersection=ratio=>cb([{isIntersecting:ratio>0,intersectionRatio:ratio}]);}
    observe(){}
    disconnect(){}
  };
  globalThis.requestAnimationFrame=cb=>{frame=cb;return 1;};
  globalThis.cancelAnimationFrame=()=>{frame=undefined;};
  const dispose=afterVisiblePaint(node,()=>count++);
  intersection(1);
  assert.equal(frame,undefined);
  document.hidden=false;
  document.dispatchEvent(new Event("visibilitychange"));
  assert.equal(count,0);
  intersection(0.1);
  assert.equal(frame,undefined);
  intersection(1);
  frame();
  assert.equal(count,1);
  node.isConnected=false;
  intersection(1);
  frame();
  assert.equal(count,1);
  dispose();
  intersection(1);
  assert.equal(frame,undefined);
});
