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
