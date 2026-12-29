const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const source = name => fs.readFileSync(path.resolve(__dirname,"../../merchant-extension",name),"utf8");

function worker() {
  const link = {key:"8765."+"x".repeat(32), account:"a".repeat(64), league:"Standard",
    path:"https://ru.pathofexile.com/trade2/search/poe2/Standard"};
  const data = {link};
  const calls = [];
  const event = {addListener() {}};
  const chrome = {
    storage:{local:{setAccessLevel(){},get:async()=>({...data}),
      set:async v=>Object.assign(data,v),remove:async keys=>keys.forEach(k=>delete data[k])}},
    alarms:{create(){},onAlarm:event},
    runtime:{onMessage:event,onStartup:event,onInstalled:event,getContexts:async()=>[],
      async sendMessage(m){calls.push(m);return {batch:{history:m.history}};}},
    offscreen:{async createDocument(){},async closeDocument(){}}
  };
  const ctx=vm.createContext({chrome,AbortController,AbortSignal,URL,
    async fetch(url,opts){
      assert.equal(url,"http://127.0.0.1:8765/api/overlay/merchant/sync");
      assert.equal(opts.credentials,"omit");
      assert.equal(opts.headers["X-Poa-Account"],link.account);
      calls.push(JSON.parse(opts.body));
      return {ok:true,json:async()=>({ready:true,added:0})};
    }});
  vm.runInContext(source("worker.js"),ctx);
  return {ctx,chrome,data,calls};
}

test("New trade site uses a verified profile before and after the receipts, without a local key",async()=>{
  for (const mismatch of [0,1,2]) {
    let checks=0, reads=0;
    const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
      accountTag:async n=>n==="correct"?"a".repeat(64):"b".repeat(64),
      readRows:rows=>({rows,skipped:0}),fetch:async(url,opts)=>{
        assert.equal(opts.credentials,"include");
        assert.equal(opts.redirect,"error");
        assert(!opts.headers["X-Poa-Link"]);
        assert(url.startsWith("https://pathofexile2.com/"));
        if(url.endsWith("my-account"))return Response.json({name:++checks===mismatch?"other":"correct"});
        if(url.includes("/history/")){reads++;return Response.json({result:[{sold:123}]});}
        return Response.json({id:"test",result:[]});
      }});
    vm.runInContext(source("trade.js"),ctx);
    const sync=ctx.sync({league:"Standard",account:"a".repeat(64),origin:"https://pathofexile2.com",history:true});
    if(mismatch)await assert.rejects(sync,/account/);
    else assert.equal((await sync).batch.sales.length,1);
    assert.equal(reads,mismatch===1?0:1);
  }
});

test("Only a successful migration persists the new site and keeps the original pairing",async()=>{
  const {ctx,data,chrome}=worker();
  const key=data.link.key;
  const send=chrome.runtime.sendMessage;
  chrome.runtime.sendMessage=async()=>({error:"account"});
  assert.equal((await ctx.run(null,true)).status,"account");
  assert(data.link.path.startsWith("https://ru.pathofexile.com/"));
  assert.equal(data.historyAt,undefined);
  assert.equal((await ctx.run(null,true)).status,"waiting");
  data.next=data.modernAt=data.historyAt=0;
  chrome.runtime.sendMessage=send;
  assert.equal((await ctx.run(null,true)).status,"ok");
  assert.equal(data.link.path,"https://pathofexile2.com/trade/history");
  assert.equal(data.link.key,key);
  assert(data.historyAt>Date.now()+19*60000);
});

test("Page fallback requires the same account and league and never sends the key to a tab",async()=>{
  const {ctx,data,calls,chrome}=worker();
  const {account,league,key}=data.link;
  data.blocked=Date.now()+3600000;
  let identity={account,league};
  chrome.tabs={query:async()=>[{id:123,url:"https://pathofexile2.com/trade/history"}],
    sendMessage:async(id,msg)=>{
      assert(!JSON.stringify(msg).includes(key));
      return {...identity,sales:[{visible:true}]};
    }};
  for (identity of [{account:"b".repeat(64),league},{account,league:"Other"}]) {
    assert.equal((await ctx.run(null,"page")).status,"tab");
  }
  identity={account,league};
  assert.equal((await ctx.run(null,"page")).status,"page");
  assert.equal(calls.filter(Boolean).length,1);
  assert(calls.at(-1).partial && data.blocked>Date.now() && !data.background);
});

test("Temporary history is opt-in, throttled and closes only its own untouched tab", async()=>{
  for (const action of ["untouched","active","changed","pinned","failed"]) {
    const {ctx,data,chrome,calls}=worker();
    const created=[],removed=[];
    let activate;
    chrome.tabs={
      onActivated:{addListener(fn){activate=fn;}, removeListener(fn){assert.equal(activate,fn);}},
      async create(opts){
        assert.equal(calls[0],null);
        assert.equal(opts.url,"https://pathofexile2.com/trade/history");
        assert.equal(opts.active,false);
        created.push(opts);
        return {id:123,active:false};
      },
      async get(id){
        assert.equal(id,123);
        return {id,status:"complete",url:action==="changed" && calls.length>1 ? "https://example.org/" : created[0].url,
          active:false,pinned:action==="pinned"};
      },
      async sendMessage(id,{account,league}){
        if (action==="active") activate({tabId:id});
        if (action==="failed") return {error:"account"};
        return {account,league,sales:[{visible:true}]};
      },
      async remove(id){removed.push(id);}
    };
    assert.equal((await ctx.run(null,"enable")).status,action==="failed"?"account":"page");
    assert.deepEqual(removed,["untouched","failed"].includes(action)?[123]:[]);
    assert(data.autoPage && data.pageAt>Date.now()+19*60000);
    await ctx.run();
    assert.equal(created.length,1);
    data.pageAt=0;
    data.blocked=Date.now()+3600000;
    await ctx.run();
    assert.equal(created.length,1);
    data.blocked=0;
    await ctx.run();
    assert.equal(created.length,2);
    await ctx.stop();
    assert(!data.autoPage && !data.link);
  }
});

test("A temporary tab can send the seller's latest listings with receipts", async()=>{
  const {ctx,data,chrome,calls}=worker();
  const link=data.link;
  const tab={id:1,url:"https://pathofexile2.com/trade/history"};
  chrome.tabs={sendMessage:async(id,msg)=>{
    assert.equal(msg.includeListings,true);
    assert(!JSON.stringify(msg).includes(link.key));
    return {account:link.account,league:link.league,sales:[{visible:true}],listings:[{name:"A"}],listings_checked:true,wait:60};
  }};
  await ctx.visibleHistory(link,new AbortController().signal,tab);
  assert.equal(calls[0].listings[0].name,"A");
  assert(calls[0].listings_checked && data.blocked>Date.now());
});

test("Page parser only accepts explicit times and known currencies",()=>{
  const ctx=vm.createContext({location:{origin:"chrome-extension://test",protocol:"chrome-extension:"}});
  vm.runInContext(source("identify.js"),ctx);
  const row=(title,unit)=>({children:[{textContent:"Ruby Ring"},
    {textContent:unit,previousSibling:{textContent:" For: 6x "}}],querySelector:()=>({title})});
  const title="December 28, 2022 at 5:30:38 PM";
  const sales=ctx.pageSales({querySelectorAll:()=>[row(title,"Exalted Orb"),row("an hour ago","Regal Orb"),row(title,"Other")]});
  assert.equal(sales.length,1);
  assert.equal(sales[0].amount,6);
  assert.equal(sales[0].currency,"exalted");
});

test("Legacy binding works without tabs and never sends the local key to the parser",async()=>{
  const {ctx,data,calls}=worker();
  assert.equal((await ctx.run()).status,"ok");
  assert.equal(calls[0],null);
  assert.equal(calls[1].origin,"https://ru.pathofexile.com");
  assert.equal(calls[1].history,true);
  assert.ok(!JSON.stringify(calls[1]).includes(data.link.key));
  await ctx.run();
  assert.equal(calls.length,3);
  data.next=0;
  await ctx.run();
  assert.equal(calls[4].history,false);
});

test("Offline, mismatched account, malicious host, pause and revoked code block site access",async()=>{
  for (const status of [403,409,500]) {
    const {ctx,calls}=worker();
    ctx.fetch=async()=>({status,ok:false});
    assert.equal((await ctx.run()).status,({403:"key",409:"account",500:"format"})[status]);
    assert.deepEqual(calls,[]);
  }
  const {ctx,data,calls}=worker();
  data.blocked=Date.now()+3600000;
  await ctx.run();
  assert.equal(calls.length,0);
  data.blocked=0;
  data.link.path="https://www.pathofexile.com.example.org/trade2/search/poe2/Standard";
  assert.equal((await ctx.run()).status,"account");
  assert.deepEqual(calls,[null]);
});

test("Stop during sync cancels delivery and does not restore a link or status",async()=>{
  const {ctx,chrome,data,calls}=worker();
  let resolve, ready;
  const started=new Promise(done=>{ready=done;});
  chrome.runtime.sendMessage=()=>new Promise(done=>{resolve=done;ready();});
  const running=ctx.run();
  await started;
  await ctx.stop();
  resolve({batch:{sales:[]}});
  await running;
  assert.deepEqual(calls,[null]);
  assert.ok(!data.link && !data.status);
});

test("A failed response still carries the site's cooldown out of the temporary document",async()=>{
  const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
    fetch:async()=>new Response("invalid",{headers:{"X-Rate-Limit-Account":"5:900:60",
      "X-Rate-Limit-Account-State":"4:900:0"}})});
  vm.runInContext(source("trade.js"),ctx);
  const response=await ctx.request("https://www.pathofexile.com","/test");
  await assert.rejects(response.json());
  assert.ok(ctx.remaining(new Error("format"))>=899);
  assert.equal(ctx.remaining({wait:3600}),3600);
});
