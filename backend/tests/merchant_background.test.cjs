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
      getManifest:()=>({version:"1.11.0"}),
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

test("1.13.4 waits for a regular window and resumes only after existing deadlines",async()=>{
  const {ctx,data,chrome}=worker();
  data.link.path="https://pathofexile2.com/trade/history";
  Object.assign(data,{autoPage:true,retryFeed:Date.now()+10000});
  let created=0, windows=[{id:2,type:"normal",incognito:true}];
  chrome.windows={getAll:async()=>windows};
  chrome.tabs={
    create:async options=>{created++; assert.equal(options.windowId,4); assert.equal(options.active,false);return {id:5};},
    get:async()=>({id:5,url:data.link.path}),
    onActivated:{addListener(){},removeListener(){}},
    remove:async()=>{},sendMessage:async()=>({account:data.link.account,league:data.link.league,
      fullHistory:true,sales:[],listings:[],listings_checked:true})
  };
  assert.equal((await ctx.run()).status,"tab");
  assert.equal(data.tabIssue,"window");
  assert.equal(data.pageAt,undefined);
  assert.equal(created,0);
  windows.push({id:4,type:"normal",focused:true});
  data.retryFeed=0;
  data.blocked=Date.now()+60000;
  await ctx.windowReady(windows[1]);
  assert.equal(created,0);
  data.blocked=0;
  await ctx.windowReady(windows[1]);
  assert.equal(created,1);
  assert.equal(data.windowWait,false);
  assert(data.lastHistory && data.lastListings);
});

test("Only initial offscreen account failures queue one opt-in session verification",async()=>{
  for (const [autoPage,checkPage,pageSignedOut,expected] of [
    [true,true,false,"waiting"],[true,false,false,"login"],[false,true,false,"login"],[true,true,true,"login"]]) {
    const {ctx,data,chrome}=worker();
    data.link.path="https://pathofexile2.com/trade/history";
    Object.assign(data,{autoPage,pageSignedOut,pageAt:Date.now()+700000});
    chrome.runtime.sendMessage=async()=>({error:"login",checkPage});
    assert.equal((await ctx.run()).status,expected);
    if(expected==="waiting") {
      assert.equal(data.retryAt,data.pageAt);
      assert(data.retryFeed>data.retryAt);
    }else assert(!data.retryFeed);
  }
});

test("Real sign-in page stops tab fallback, creation failure never reserves a phantom page",async()=>{
  const {ctx,data,chrome}=worker();
  data.link.path="https://pathofexile2.com/trade/history";
  chrome.tabs={create:async()=>{throw Error("no window");}};
  assert.equal((await ctx.run(null,"enable")).status,"tab");
  assert.equal(data.tabIssue,"create");
  assert(!data.pageAt);
  chrome.tabs={create:async()=>({id:4}),get:async()=>({id:4,url:"https://pathofexile2.com/login"}),
    onActivated:{addListener(){},removeListener(){}},remove:async()=>{}};
  assert.equal((await ctx.run()).status,"login");
  assert.equal(data.pageSignedOut,true);
  assert.equal(data.retryFeed,0);
});

test("1.13.4 migration queues failed feeds but does not touch successful schedules",async()=>{
  for (const status of ["login","website","tab","page"]) {
    const {ctx,chrome,data}=worker();
    chrome.runtime.getManifest=()=>({version:"1.13.4"});
    ctx.fetch=async()=>Response.json({ok:true});
    data.link.path="https://pathofexile2.com/trade/history";
    Object.assign(data,{autoPage:true,status,reloadAttempt:{version:"1.13.4"},listingAt:Date.now()+300000});
    await ctx.installed();
    assert.equal(data.retryAt,status==="page"?undefined:data.listingAt);
  }
});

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
        assert(url.startsWith("https://pathofexile2.com/api/trade/"));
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

test("Listing searches use the site's own trade API, query ID and PoE 2 realm",async()=>{
  for (const [origin,base,realm] of [["https://pathofexile2.com","/api/trade","&realm=poe2"],
    ["https://www.pathofexile.com","/api/trade2",""],["https://ru.pathofexile.com","/api/trade2",""]]) {
    const urls=[];
    const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
      readRows:rows=>({rows,skipped:0}),fetch:async(url,opts)=>{
        urls.push(url);
        if(opts.method==="POST")return Response.json({id:"test",result:["one"],total:32});
        return Response.json({result:[{name:"A"}]});
      }});
    vm.runInContext(source("trade.js"),ctx);
    const {batch,listingTotal}=await ctx.readListings(origin,"Test%20League","seller",{league:"Test League",listings:[]});
    assert.deepEqual(urls,[origin+base+"/search/poe2/Test%20League",origin+base+"/fetch/one?query=test"+realm]);
    assert(batch.listings_checked && batch.listings.length===1 && batch.partial);
    assert.equal(listingTotal,32);
  }
});

test("All 51 active offers load serially, with one final short page",async()=>{
  const sizes=[];
  const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
    readRows:rows=>({rows}),fetch:async(url,opts)=>{
      if(opts.method==="POST")return Response.json({id:"test",total:51,result:Array.from({length:51},(_,i)=>String(i))});
      const ids=url.split("/fetch/")[1].split("?")[0].split(",");
      sizes.push(ids.length);
      return Response.json({result:ids.map(id=>({id}))});
    }});
  vm.runInContext(source("trade.js"),ctx);
  const {batch}=await ctx.readListings("https://pathofexile2.com","Test","seller",{league:"Test",listings:[],partial:false});
  assert.deepEqual(sizes,[10,10,10,10,10,1]);
  assert.equal(batch.listing_total,51);
  assert.equal(batch.listings.length,51);
  assert.equal(batch.partial,false);
});

test("A capped 50 of 52 search uses the opposite window only for the two missing IDs",async()=>{
  const sizes=[];
  const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
    readRows:rows=>({rows}),fetch:async(url,opts)=>{
      if(opts.method==="POST"){
        const asc=JSON.parse(opts.body).sort.indexed==="asc";
        return Response.json({id:asc?"older":"recent",total:52,result:Array.from({length:50},(_,i)=>String(asc?51-i:i))});
      }
      const ids=url.split("/fetch/")[1].split("?")[0].split(",");
      sizes.push(ids.length);
      if(ids.includes("51"))assert(url.includes("query=older"));
      return Response.json({result:ids.map(id=>({id}))});
    }});
  vm.runInContext(source("trade.js"),ctx);
  const {batch}=await ctx.readListings("https://pathofexile2.com","Test","seller",{league:"Test",listings:[]});
  assert.deepEqual(sizes,[10,10,10,10,10,2]);
  assert.equal(batch.listings.length,52);
  assert.equal(batch.listings_partial,false);
});

test("A failed second page cannot replace the last usable snapshot with only ten items",async()=>{
  const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
    readRows:rows=>({rows,skipped:0}),fetch:async(url,opts)=>{
      if(opts.method==="POST")return Response.json({id:"test",result:Array.from({length:11},(_,n)=>String(n))});
      if(url.includes("/fetch/10?"))return new Response("",{status:429});
      return Response.json({result:Array(10).fill({name:"A"})});
    }});
  vm.runInContext(source("trade.js"),ctx);
  const res=await ctx.readListings("https://pathofexile2.com","Test","seller",{league:"Test",listings:[]});
  assert.equal(res.listingError,"limit");
  assert(res.wait>=3600 && !res.batch.listings_checked && res.batch.partial);
  assert.equal(res.batch.listings.length,0);
});

test("Alarms follow the next available slot across restart, fallback, and rate limits",async()=>{
  const {ctx,data,chrome}=worker();
  let alarm;
  chrome.alarms.create=(name,opts)=>{
    if (name==="merchant-local") return assert.equal(opts.periodInMinutes,1);
    assert.equal(name,"merchant");alarm=opts;
  };
  const now=Date.now();
  data.autoPage=true;
  data.pageAt=now+1200000;
  data.retryFeed=now+3600000;
  await ctx.startSchedule();
  assert.equal(alarm.when,data.pageAt);
  assert.equal(alarm.periodInMinutes,5);
  data.blocked=now+7200000;
  await ctx.schedule();
  assert.equal(alarm.when,data.blocked);
  data.blocked=0;
  data.next=now+300000;
  data.autoPage=false;
  await ctx.schedule();
  assert.equal(alarm.when,data.next);
});

test("After a pause retry listings once on an existing tab, without advancing receipts or opening a tab",async()=>{
  for (const mode of ["success","absent","pausedAgain"]) {
    const {ctx,data,chrome,calls}=worker();
    const now=Date.now();
    Object.assign(data,{autoPage:true,pageAt:now+900000,retryFeed:now+1800000,lastHistory:now-300000,
      listingError:"limit",listingAt:now+20000,blocked:now+60000,lastListings:now-1200000});
    let alarm,queries=0;
    chrome.alarms.create=(name,opts)=>{alarm=opts;};
    chrome.tabs={
      query:async()=>{queries++;return mode==="absent"?[]:[{id:1,url:"https://pathofexile2.com/trade/history"}];},
      sendMessage:async(id,msg)=>{
        assert(msg.listingsOnly && msg.includeListings && !msg.key);
        const info={account:msg.account,league:msg.league,sales:[{visible:true}]};
        return mode==="pausedAgain"?{...info,listingError:"limit",wait:90}:
          {...info,listings_checked:true,listings:[{name:"A"}],listingTotal:1};
      }
    };
    await ctx.startSchedule();
    assert.equal(alarm.when,data.blocked);
    assert.equal(calls.length,0);
    data.blocked=0;
    await ctx.run();
    assert.equal(alarm.when,data.listingAt);
    assert.equal(queries,0);
    data.listingAt=now-1;
    await ctx.run();
    assert.equal(queries,1);
    assert.equal(data.lastHistory,now-300000);
    assert.equal(alarm.when,data.pageAt);
    if(mode==="success"){
      assert.equal(calls.at(-1).history,false);
      assert.equal(calls.at(-1).sales.length,0);
      assert.equal(calls.at(-1).listings.length,1);
      assert(data.lastListings>=now && !data.listingError);
    }else{
      assert.deepEqual(calls,[null]);
      assert.equal(data.lastListings,now-1200000);
    }
    data.blocked=0;
    data.listingAt=now-1;
    await ctx.run();
    assert.equal(queries,1);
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

test("An empty history waits for rendering, then reads listings once without sending the seller to localhost",async()=>{
  let listener, searches=0, seller="test#1234";
  const ctx=vm.createContext({location:new URL("https://pathofexile2.com/trade/history"),
    chrome:{runtime:{id:"test",onMessage:{addListener(fn){listener=fn;}}}},
    document:{
      querySelector:()=>({textContent:"Standard"}),
      querySelectorAll:sel=>sel.startsWith("button")?[{dataset:{text:seller}}]:[]
    },
    readListings:async(origin,encoded,name,batch)=>{
      searches++;
      assert.equal(name,"test#1234");
      return {batch:{...batch,listings_checked:true,listings:[{name:"A"}]},listingTotal:23};
    }
  });
  vm.runInContext(source("identify.js"),ctx);
  ctx.accountTag=async name=>name==="test#1234"?"a".repeat(64):"b".repeat(64);
  const read=waitForRows=>new Promise(resolve=>listener({
    type:"read-history",account:"a".repeat(64),league:"Standard",includeListings:true,waitForRows
  },{id:"test"},resolve));
  assert.equal((await read(true)).error,"receipts");
  assert.equal(searches,0);
  const result=await read(false);
  assert(result.listings_checked && result.listings.length===1 && result.listingTotal===23);
  assert(!JSON.stringify(result).includes(seller));
  seller="other#1234";
  assert.equal((await read(false)).error,"account");
  assert.equal(searches,1);
});

test("Detailed history survives localized titles, missing DOM currencies and is reported to the popup",async()=>{
  let listener, reads=0;
  const title="December 28, 2022 at 5:30:38 PM";
  const row=unit=>({children:[{textContent:"Sapphire Ring"},
    {textContent:unit,previousSibling:{textContent:" For: 1x "}}],querySelector:()=>({title})});
  let unit="Orb of Transmutation";
  const ctx=vm.createContext({location:new URL("https://pathofexile2.com/trade/history"),
    chrome:{runtime:{id:"test",onMessage:{addListener(fn){listener=fn;}}}},
    document:{querySelector:()=>({textContent:"Standard"}),
      querySelectorAll:sel=>sel.startsWith("button")?[{dataset:{text:"test#1234"}}]:[row(unit)]},
    apiPath:()=>"/api/trade",remaining:()=>0,
    request:async()=>{reads++;return {json:async()=>({result:[{item:{id:"ring",name:"",baseType:"Кольцо с сапфиром",
      frameType:0,ilvl:63},time:title.replace(" at "," "),price:{amount:1,currency:"transmute"}}]})};}
  });
  vm.runInContext(source("identify.js"),ctx);
  vm.runInContext(source("receipts.js"),ctx);
  ctx.accountTag=async()=>"a".repeat(64);
  const read=()=>new Promise(resolve=>listener({
    type:"read-history",account:"a".repeat(64),league:"Standard",includeDetails:true,includeListings:false
  },{id:"test"},resolve));
  for (unit of ["Orb of Transmutation","Unrecognized"]) {
    const result=await read();
    assert(result.fullHistory && result.sales[0].details.level===63);
  }
  assert.equal(reads,2);
  const w=worker();
  const link=w.data.link;
  w.chrome.tabs={sendMessage:async()=>({...await read(),account:link.account,league:link.league})};
  await w.ctx.visibleHistory(link,new AbortController().signal,{id:5,url:"https://pathofexile2.com/trade/history"},false);
  assert.equal(w.calls.at(-1).partial,false);
  assert.equal(w.data.detailCount,1);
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
  const extra=ctx.pageSales({querySelectorAll:()=>[row(title,"Orb of Transmutation"),row(title,"Сфера превращения")]});
  assert.equal(extra.length,2);
  assert(extra.every(s=>s.currency==="transmute"));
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
    assert.equal((await ctx.run()).status,({403:"key",409:"account",500:"local_error"})[status]);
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

test("A missing local acknowledgement never advances timestamps or replays the write",async()=>{
  const {ctx,data}=worker();
  let writes=0;
  ctx.fetch=async(url,opts)=>{
    if(opts.body==="null")return Response.json({ready:true});
    writes++;
    throw new Error("timeout");
  };
  assert.equal((await ctx.run()).status,"unconfirmed");
  assert.equal(writes,1);
  assert(!data.lastHistory && !data.lastListings && !data.checked);
});

test("A malformed 200 acknowledgement is not proof of a successful write",async()=>{
  const {ctx,data}=worker();
  ctx.fetch=async(url,opts)=>Response.json(opts.body==="null"?{ready:true}:{});
  assert.equal((await ctx.run()).status,"unconfirmed");
  assert.equal(data.historyError,"unconfirmed");
  assert.equal(data.listingError,"unconfirmed");
  assert(!data.lastHistory && !data.lastListings && !data.checked);
});

test("An earlier history alarm preserves the large stash deadline across a worker restart",async()=>{
  const {data}=worker();
  const now=Date.now();
  Object.assign(data,{next:now+600000,listingAt:now+600000,historyAt:now-1,lastListings:now-600000,
    listingError:"rows",lastHistory:now-1200000});
  const reloaded=worker();
  Object.assign(reloaded.data,data);
  const {ctx,chrome,calls}=reloaded;
  assert.equal(ctx.dueAt(data,now),data.historyAt);
  chrome.runtime.sendMessage=async msg=>{
    calls.push(msg);
    return {batch:{history:true,sales:[],listings:[],history_partial:false}};
  };
  await ctx.run();
  assert(calls[1].history && !calls[1].listings);
  assert.equal(reloaded.data.lastListings,data.lastListings);
  assert.equal(reloaded.data.listingError,"rows");
  assert.equal(reloaded.data.next,data.next);
  assert.equal(ctx.dueAt(reloaded.data,Date.now()),data.next);
  await ctx.run();
  assert.equal(calls.length,3);
});

test("Expired session never opens a fallback tab and recovery clears only the checked error",async()=>{
  const {ctx,data,chrome}=worker();
  const now=Date.now();
  Object.assign(data,{lastHistory:now-1200000,lastListings:now-600000,autoPage:true});
  let tabs=0;
  chrome.tabs={create:async()=>{tabs++;}};
  chrome.runtime.sendMessage=async()=>({error:"login"});
  assert.equal((await ctx.run()).status,"login");
  assert.equal(tabs,0);
  assert.equal(data.historyError,"login");
  assert.equal(data.listingError,"login");
  assert.equal(data.lastHistory,now-1200000);
  assert.equal(data.lastListings,now-600000);
  Object.assign(data,{next:0,retryAt:0,listingAt:now+600000});
  chrome.runtime.sendMessage=async()=>({batch:{history:true,sales:[],listings:[]}});
  await ctx.run();
  assert.equal(data.historyError,null);
  assert.equal(data.listingError,"login");
  assert.equal(data.lastListings,now-600000);
});

test("A verified, empty receipts read makes no search when listings are not due",async()=>{
  const urls=[];
  const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
    accountTag:async()=>"a".repeat(64),readRows:rows=>({rows,skipped:0}),fetch:async url=>{
      urls.push(url);
      return Response.json(url.endsWith("my-account")?{name:"seller"}:{result:[]});
    }});
  vm.runInContext(source("trade.js"),ctx);
  const {batch}=await ctx.sync({league:"Standard",account:"a".repeat(64),
    origin:"https://pathofexile2.com",history:true,listings:false});
  assert.equal(urls.length,3);
  assert.equal(urls.filter(url=>url.includes("/search/")).length,0);
  assert(batch.history && !batch.history_partial && !batch.listings_checked);
});

test("A logged-out history tab cannot replay old DOM rows or continue to listings",async()=>{
  let listener,searches=0;
  const ctx=vm.createContext({location:new URL("https://pathofexile2.com/trade/history"),
    chrome:{runtime:{id:"test",onMessage:{addListener(fn){listener=fn;}}}},
    document:{querySelector:()=>({textContent:"Standard"}),
      querySelectorAll:sel=>sel.startsWith("button")?[{dataset:{text:"test#1234"}}]:[]},
    apiPath:()=>"/api/trade",remaining:()=>0,readRows(){},request:async()=>{throw Error("login");},
    readListings:async()=>{searches++;}});
  vm.runInContext(source("identify.js"),ctx);
  ctx.accountTag=async()=>"a".repeat(64);
  ctx.pageSales=()=>[{sold:1672500000,name:"Ring",amount:1,currency:"exalted",index:0}];
  const result=await new Promise(resolve=>listener({
    type:"read-history",account:"a".repeat(64),league:"Standard",includeDetails:true,includeListings:true
  },{id:"test"},resolve));
  assert.equal(result.error,"login");
  assert.equal(result.sales,undefined);
  assert.equal(searches,0);
});

test("A session error on a temporary page closes the tab and backs off before another probe",async()=>{
  const {ctx,data,chrome,calls}=worker();
  const tab={id:1,url:"https://pathofexile2.com/trade/history",active:false,status:"complete"};
  let closed=0;
  chrome.tabs={onActivated:{addListener(){},removeListener(){}},
    create:async()=>tab,get:async()=>tab,remove:async()=>{closed++;},
    sendMessage:async()=>({error:"login"})};
  assert.equal((await ctx.run(null,"enable")).status,"login");
  assert.equal(closed,1);
  assert.equal(data.retryFeed,0);
  assert.equal(data.historyError,"login");
  assert.equal(data.listingError,"login");
  assert(data.retryAt>Date.now());
  await ctx.run();
  assert.deepEqual(calls,[null]);
});

test("A longer Retry-After also locks subsequent requests in the same page",async()=>{
  let requests=0;
  const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
    fetch:async()=>{requests++;return new Response("",{status:429,headers:{"Retry-After":"7200"}});}});
  vm.runInContext(source("trade.js"),ctx);
  for(let i=0;i<2;i++) await assert.rejects(ctx.request("https://pathofexile2.com","/test"),/limit/);
  assert.equal(requests,1);
  assert(ctx.remaining()>=7199);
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

test("Independent clocks for page receipts and listings, even without visible sales", async()=>{
  const {ctx,data,calls,chrome}=worker();
  const {account,league,key}=data.link;
  const tab={id:1,url:"https://pathofexile2.com/trade/history"};
  const responses=[
    {sales:[],listings:[{name:"A"}],listings_checked:true},
    {sales:[{visible:true}],listingError:"website"},
    {sales:[{visible:true}],listings:[],listings_checked:true}
  ];
  chrome.tabs={query:async()=>[tab],sendMessage:async(id,msg)=>{
    assert(msg.includeListings);
    return {account,league,...responses.shift()};
  }};
  data.next=Date.now()+60000; // a rejected session probe is not a listing search
  assert.equal((await ctx.run(null,"page")).status,"partial");
  assert.equal(data.lastHistory,undefined);
  assert.equal(data.historyError,"receipts");
  assert.equal(data.listingCount,1);
  assert.equal(calls.at(-1).history,false);
  assert.equal(data.link.key,key);
  assert.equal(data.link.path,tab.url);
  const at=data.lastListings;
  data.listingAt=0;
  assert.equal((await ctx.run(null,"page")).status,"partial");
  assert.equal(data.lastListings,at);
  assert.equal(data.listingError,"website");
  assert.equal(data.historyError,null);
  assert(data.lastHistory && !calls.at(-1).listings_checked);
  data.listingAt=0;
  assert.equal((await ctx.run(null,"page")).status,"page");
  assert.equal(data.listingCount,0);
  assert.equal(data.listingError,null);
});

test("Background history format failure still permits a verified listing snapshot",async()=>{
  for (const mode of ["history","listings","limited","rows","offline"]) {
    let searches=0;
    const ctx=vm.createContext({AbortSignal,chrome:{runtime:{onMessage:{addListener(){}}}},
      accountTag:async()=>"a".repeat(64),readRows:rows=>({rows,skipped:0}),fetch:async url=>{
        if(mode==="offline")throw new TypeError("Failed to fetch");
        if(url.endsWith("my-account"))return Response.json({name:"seller"});
        if(url.includes("/history/")){
          if(mode==="limited")return new Response("",{status:429});
          return Response.json(mode==="history"?{}:{result:[{sold:123}]});
        }
        if(url.includes("/fetch/"))return Response.json({result:[]});
        searches++;
        if(mode==="listings")return new Response("",{status:502});
        return Response.json({id:"test",result:mode==="rows"?["abc"]:[]});
      }});
    vm.runInContext(source("trade.js"),ctx);
    const run=ctx.sync({league:"Standard",account:"a".repeat(64),origin:"https://pathofexile2.com",history:true});
    if(["limited","offline"].includes(mode)){
      await assert.rejects(run,mode==="limited"?/limit/:/website/);
      assert.equal(searches,0);
      continue;
    }
    const result=await run;
    assert.equal(searches,1);
    assert.equal(result.batch.history,mode!=="history");
    assert.equal(!!result.batch.listings_checked,mode==="history");
    if(mode==="history")assert.equal(result.historyError,"format");
    else assert.equal(result.listingError,mode==="rows"?"rows":"website");
  }
});

test("A paused manual read never initiates listing requests or resets the cooldown",async()=>{
  const {ctx,chrome,data}=worker();
  const blocked=data.blocked=Date.now()+60000;
  chrome.tabs={query:async()=>[{id:1,url:"https://pathofexile2.com/trade/history"}],
    sendMessage:async(id,{account,league,includeListings,includeDetails})=>{
      assert.equal(includeDetails,false);
      assert.equal(includeListings,false);
      return {account,league,sales:[{visible:true}]};
    }};
  assert.equal((await ctx.run(null,"page")).status,"page");
  assert.equal(data.blocked,blocked);
  assert.equal(data.lastListings,undefined);
});

test("Temporary page fallback after a failed background profile uses the selected account",async()=>{
  const {ctx,chrome,data,calls}=worker();
  data.autoPage=true;
  chrome.runtime.sendMessage=async()=>({error:"website"});
  const tab={id:10,url:"https://pathofexile2.com/trade/history",active:false,status:"complete"};
  chrome.tabs={onActivated:{addListener(){},removeListener(){}},
    create:async()=>tab,get:async()=>tab,remove:async()=>{},
    sendMessage:async(id,{account,league,includeListings})=>{
      assert(includeListings);
      return {account,league,sales:[{visible:true}],listings_checked:true,listings:[]};
    }};
  assert.equal((await ctx.run()).status,"page");
  assert(data.autoPage && data.pageAt>Date.now() && data.lastListings && data.lastHistory);
  assert(calls.at(-1).listings_checked);
  await ctx.run();
  assert.equal(calls.length,2);
});

test("Paused startup reports the exact deadline to localhost but makes no trade requests",async()=>{
  const {ctx,data,calls}=worker();
  data.blocked=Date.now()+10800000;
  data.status="limit";
  let report;
  ctx.fetch=async(url,opts)=>{
    assert.equal(url,"http://127.0.0.1:8765/api/overlay/merchant/monitor");
    report=JSON.parse(opts.body);
    assert(!opts.body.includes(data.link.key));
    return Response.json({ok:true});
  };
  await ctx.tick();
  assert.equal(report.status,"limit");
  assert.equal(report.next,Math.ceil(data.blocked/1000));
  assert.equal(calls.length,0);
});
test("A large stash spaces full scans, then recovers after a transient local failure",async()=>{
  const {ctx,data,chrome}=worker();
  ctx.fetch=async()=>{throw Error("offline")};
  await ctx.run();
  assert(data.retryAt>Date.now());
  data.retryAt=0;
  ctx.fetch=async()=>Response.json({ready:true,added:0});
  chrome.runtime.sendMessage=async()=>({batch:{history:true,listings_checked:true,listings:Array(84).fill({})}});
  await ctx.run();
  assert(data.next>Date.now()+14*60000);
  assert(!data.retryAt && !data.failures);
});

test("After cooldown a full sync resumes once and a heartbeat cannot initiate site traffic",async()=>{
  const {ctx,data,chrome}=worker();
  let requests=0, notifications=0, delivered=0;
  ctx.fetch=async(url,opts)=>{
    if(url.endsWith("/monitor")) notifications++;
    else if(opts.body!=="null") delivered++;
    return Response.json({ready:true,added:0});
  };
  chrome.runtime.sendMessage=async()=>{requests++;return {batch:{history:true,sales:[],listings_checked:true,listings:[]}};};
  data.blocked=Date.now()+10000;
  await ctx.tick();
  assert.equal(requests,0);
  data.blocked=Date.now()-1;
  await ctx.tick();await ctx.report();await ctx.tick();
  assert.equal(requests,1);
  assert.equal(delivered,1);
  assert.equal(notifications,4);
  assert(data.lastListings && data.lastHistory);
});

test("Only a paired newer local package reloads once, retaining a site cooldown",async()=>{
  const {ctx,data,chrome}=worker();
  const link=data.link, blocked=data.blocked=Date.now()+10800000;
  let loads=0, last;
  const target={version:"1.12.0",revision:"a".repeat(64)};
  chrome.runtime.reload=()=>{loads++};
  ctx.fetch=async(url,opts)=>{
    assert.match(url,/127\.0\.0\.1:8765\/api\/overlay\/merchant\/monitor$/);
    last=JSON.parse(opts.body);
    return Response.json({ok:true,extension:target});
  };
  await Promise.all([ctx.report(),ctx.report()]);
  assert.equal(loads,1);
  assert.equal(last.version,"1.11.0");
  assert.equal(data.blocked,blocked);
  assert.deepEqual(data.link,link);
  const updated=worker();
  Object.assign(updated.data,data);
  updated.chrome.runtime.getManifest=()=>({version:"1.12.0"});
  updated.chrome.runtime.reload=()=>{loads++};
  updated.ctx.fetch=ctx.fetch;
  await updated.ctx.installed();
  assert.equal(last.version,"1.12.0");
  assert.equal(last.revision,target.revision);
  assert.equal(updated.data.verifiedPackage,target.version);
  assert.deepEqual(updated.data.link,link);
  assert.equal(loads,1);
  assert.equal(updated.data.blocked,blocked);
});
test("Same-version file changes are picked up but mismatches cannot loop",async()=>{
  const {ctx,chrome,data}=worker();
  let loads=0;
  chrome.runtime.reload=()=>{loads++};
  const ext={version:"1.11.0",revision:"a".repeat(64)};
  ctx.fetch=async()=>Response.json({ok:true,extension:ext});
  await ctx.report();await ctx.report();
  assert.equal(loads,0);
  ext.revision="b".repeat(64);
  await ctx.report();
  assert.equal(loads,1);
  const failed=worker();
  Object.assign(failed.data,data);
  failed.ctx.fetch=ctx.fetch;
  failed.chrome.runtime.reload=()=>{loads++};
  await failed.ctx.report();await failed.ctx.report();
  assert.equal(loads,1);
});
test("No reload on a downgrade, bad reply, rejected key, ongoing sync or unpair",async()=>{
  for (const reason of ["old","bad","denied","busy","unlink","offline"]) {
    const {ctx,chrome,data}=worker();
    let loads=0;
    chrome.runtime.reload=()=>{loads++};
    ctx.fetch=async()=>{
      if(reason==="offline")throw Error("offline");
      if(reason==="unlink")delete data.link;
      if(reason==="busy")vm.runInContext("active=new AbortController()",ctx);
      return Response.json({ok:true,extension:{version:reason==="old"?"1.9.9":"1.12.0",
        revision:reason==="bad"?"invalid":"a".repeat(64)}},{status:reason==="denied"?403:200});
    };
    await ctx.report();
    assert.equal(loads,0,reason);
  }
});
test("A challenged offscreen page is distinct from expired credentials",async()=>{
  const ctx=vm.createContext({chrome:{runtime:{onMessage:{addListener(){}}}},AbortSignal});
  vm.runInContext(require("node:fs").readFileSync(require("node:path").join(__dirname,"../../merchant-extension/trade.js"),"utf8"),ctx);
  for(const [status,type,reason] of [[403,"text/html","website"],[403,"application/json","login"],[401,"text/html","login"]]){
    ctx.fetch=async()=>new Response("",{status,headers:{"Content-Type":type}});
    await assert.rejects(ctx.request("https://pathofexile2.com","/internal-api/my-account"),new RegExp(reason));
  }
});

test("Explicit recheck respects page cooldown and requires opt-in",async()=>{
  const {ctx,chrome,data,calls}=worker();
  data.link.path="https://pathofexile2.com/trade/history";
  data.autoPage=true;data.pageAt=Date.now()+60000;
  assert.equal((await ctx.run(null,"recheck")).status,"waiting");
  assert.equal(calls.length,1);
  assert.equal(data.retryAt,data.pageAt);
  data.autoPage=false;
  chrome.runtime.sendMessage=async()=>({error:"login"});
  assert.equal((await ctx.run(null,"recheck")).status,"login");
});
test("Upgrade preserves longer retry and history deadlines",async()=>{
  const {ctx,chrome,data}=worker();
  chrome.runtime.getManifest=()=>({version:"1.13.0"});
  ctx.fetch=async()=>Response.json({ok:true});
  data.link.path="https://pathofexile2.com/trade/history";
  Object.assign(data,{autoPage:true,status:"login",reloadAttempt:{version:"1.13.0"},
    retryAt:Date.now()+120000,historyAt:Date.now()+300000});
  await ctx.installed();
  assert.equal(data.retryAt,data.historyAt);
});
test("A completed sync clears its transient limit on the next heartbeat only",async()=>{
  const {ctx,data}=worker();
  let state;
  ctx.fetch=async(_,r)=>{state=JSON.parse(r.body);return Response.json({ok:true});};
  Object.assign(data,{status:"limit",blocked:Date.now()-1,checked:Date.now()-2,attempted:Date.now()-10});
  await ctx.report();
  assert.equal(state.status,"ok");
  data.listingError="limit";
  await ctx.report();
  assert.equal(state.status,"limit");
});

test("A slow localized history page can sync before images load and closes only its own tab", async()=>{
  assert.equal(JSON.parse(source("manifest.json")).content_scripts[0].run_at,"document_end");
  for (const suffix of ["/ru/trade/history/","/trade/history?view=history","/trade/history/#history"]) {
    const {ctx,data,chrome,calls}=worker();
    ctx.setTimeout=resolve=>resolve();
    let reads=0, closed=0, gets=0;
    const url="https://pathofexile2.com"+suffix;
    chrome.tabs={
      onActivated:{addListener(){},removeListener(){}},
      create:async()=>({id:42,active:false}),
      get:async()=>({id:42,url:++gets<26?"":url,status:"loading",active:false}),
      remove:async id=>{assert.equal(id,42);closed++;},
      sendMessage:async(id,{account,league})=>{
        if (++reads===1) throw Error("Could not establish connection. Receiving end does not exist.");
        return {account,league,sales:[{visible:true}],listings:[{name:"A"}],listings_checked:true};
      },
    };
    assert.equal((await ctx.run(null,"enable")).status,"page");
    assert.equal(reads,2);
    assert.equal(closed,1);
    assert.equal(calls.length,2);
    assert(data.lastHistory && data.lastListings);
  }
});

test("Temporary document refuses external redirects and cannot replay a lost response", async()=>{
  for (const mode of ["redirect","disconnect","receiver"]) {
    const {ctx,data,chrome,calls}=worker();
    ctx.setTimeout=resolve=>resolve();
    const url=mode==="redirect"?"https://pathofexile2.com.example.org/trade/history":"https://pathofexile2.com/trade/history";
    let closes=0,reads=0;
    chrome.tabs={
      onActivated:{addListener(){},removeListener(){}},
      create:async()=>({id:1,active:false}),
      get:async()=>({id:1,active:false,status:"complete",url}),
      remove:async()=>{closes++;},
      sendMessage:async()=>{reads++;throw Error(mode==="disconnect"?"Port closed":"Receiving end does not exist.");}
    };
    const result=await ctx.run(null,"enable");
    assert.equal(result.status,mode==="disconnect"?"website":"tab");
    assert.equal(reads,mode==="redirect"?0:mode==="disconnect"?1:60);
    assert.equal(closes,mode==="redirect"?0:1);
    if (mode!=="disconnect") assert.equal(data.tabIssue,mode);
    assert.equal(calls.length,1);
    assert(!data.lastHistory && !data.lastListings);
  }
});

test("1.13.3 queues tab recovery once after all reserved deadlines, without creating a tab at install",async()=>{
  for (const autoPage of [true,false]) {
    const {ctx,chrome,data}=worker();
    chrome.runtime.getManifest=()=>({version:"1.13.3"});
    ctx.fetch=async()=>Response.json({ok:true});
    data.link.path="https://pathofexile2.com/trade/history";
    Object.assign(data,{autoPage,status:"tab",reloadAttempt:{version:"1.13.3"},
      pageAt:Date.now()+200000,blocked:Date.now()+500000});
    await ctx.installed();
    assert.equal(data.retryAt,autoPage?data.blocked:undefined);
    assert.equal(data.reloadAttempt,undefined);
  }
});
