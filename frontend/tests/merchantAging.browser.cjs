// Run after "next build": BROWSER_BIN=<Chromium executable> node tests/merchantAging.browser.cjs
// The app and all synthetic API fixtures are served on one ephemeral loopback port.
const {spawn}=require("node:child_process"),{createServer}=require("node:http"),fs=require("node:fs"),path=require("node:path"),os=require("node:os"),assert=require("node:assert/strict");
const out=path.resolve(__dirname,"../out"),root=require("node:fs/promises");
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function run(){
 const now=()=>Date.now()/1000,at=Math.floor(now()),name="Golden Test Signet";
 let mode="old";
 const fixture=()=>({scope:"fixture",version:1,league:"Test League",disputed:{},pending:{},balances:{},
   merchant:{grid:Array.from({length:12},(_,i)=>i===2?"..#.........":i===5?".......#....":"............"),items:[],fits:true,seen:at,layout:"test",rejected:0},aging:mode==="unknown"?null:
   {at,expires:at+900,map_expires:at+120,partial:mode==="partial",observed:mode==="partial"?100:3,total:mode==="partial"?136:3,
    items:mode==="sold"?[]:mode==="partial"?Array.from({length:8},(_,i)=>({name:"Sample Item "+i,base:"Iron Ring",since:at-172800-i*3600,box:[i,0,1,1]})):[{name,base:"Iron Ring",since:at-172800,box:[2,2,1,1]},
     {name:"Copper Test Loop",base:"Ruby Ring",since:at-190800,box:[7,5,1,1]},
     {name:"Test Gauntlets",base:"Riveted Mitts",since:at-201600,box:null}]}});
 const srv=createServer((req,res)=>{
   const u=new URL(req.url,"http://127.0.0.1").pathname;
   if(u.startsWith("/api/")){
     res.writeHead(u==="/api/panels"?200:503,{"content-type":"application/json","cache-control":"no-store"});
     return res.end(JSON.stringify(u==="/api/panels"?fixture():{}));
   }
   const f=path.resolve(out,"."+(u==="/overlay"?"/overlay.html":u));
   if(!f.startsWith(out+path.sep)||!fs.existsSync(f)||!fs.statSync(f).isFile()){res.writeHead(404);return res.end();}
   res.setHeader("Content-Security-Policy","default-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:");
   res.setHeader("content-type",({".html":"text/html; charset=utf-8",".js":"application/javascript",".css":"text/css",".woff2":"font/woff2"})[path.extname(f)]||"application/octet-stream");fs.createReadStream(f).pipe(res);
 });
 await new Promise(resolve=>srv.listen(0,"127.0.0.1",resolve));
 const url="http://127.0.0.1:"+srv.address().port;
 const profile=await root.mkdtemp(path.join(os.tmpdir(),"poa-merchant-48h-"));
 const bin=process.env.BROWSER_BIN||"C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
 const proc=spawn(bin,["--headless=new","--disable-gpu","--disable-background-networking","--disable-extensions","--no-first-run","--no-default-browser-check","--remote-debugging-address=127.0.0.1","--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"],{windowsHide:true,stdio:"ignore"});
 let ws;
 try{
   let port;
   for(let i=0;i<80&&!port;i++){await sleep(100);try{port=Number((await root.readFile(path.join(profile,"DevToolsActivePort"),"utf8")).split("\n")[0]);}catch{}}
   assert.ok(port,"Chromium DevTools unavailable");
   const page=(await (await fetch("http://127.0.0.1:"+port+"/json/list")).json()).find(p=>p.type==="page");
   ws=new WebSocket(page.webSocketDebuggerUrl);
   await new Promise((ok,fail)=>{ws.onopen=ok;ws.onerror=fail;});
   let seq=0;const waiting=new Map();
   ws.onmessage=e=>{const m=JSON.parse(e.data);if(waiting.has(m.id)){const k=waiting.get(m.id);waiting.delete(m.id);if(m.error)k.fail(Error(m.error.message));else k.ok(m.result);}};
   const cmd=(method,params={})=>new Promise((ok,fail)=>{const id=++seq;waiting.set(id,{ok,fail});ws.send(JSON.stringify({id,method,params}));});
   const js=async expression=>{const r=await cmd("Runtime.evaluate",{expression,returnByValue:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text);return r.result.value;};
   const has=async expr=>{for(let i=0;i<95;i++){if(await js(expr))return;await sleep(150);}throw Error("Not observed: "+expr+"; "+(await js("document.body.innerText")).slice(0,800));};
   await cmd("Page.enable");
   await cmd("Emulation.setDeviceMetricsOverride",{width:1100,height:1200,deviceScaleFactor:1,mobile:false});
   // Document CSP only permits requests to this fixture origin.
   await cmd("Page.addScriptToEvaluateOnNewDocument",{source:"localStorage.setItem('poa_ui_language_v1','ru');Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.testCopied=text;}}});"});
   await cmd("Page.navigate",{url:url+"/overlay"});
   const tab='Array.from(document.querySelectorAll("button")).find(b=>["Stash","Сундук"].includes(b.title))';
   await has('!!('+tab+')');await js('('+tab+').click()');
   const selector='section[aria-label="Merchant highlights"],section[aria-label="Подсветка у торговца"]';
   const s='document.querySelector('+JSON.stringify(selector)+')';
   await has(s+'?.innerText.includes("Golden Test Signet")');
   assert.equal(await js(s+'.querySelector("[role=img]")'),null); // cached map is never an aging position
   assert.match(await js(s+'.innerText'),/48 (ч|h)/);
   assert.match(await js(s+'.innerText'),/Введите слова для поиска/);
   assert.equal(await js('window.testCopied===undefined'),true); // no automatic clipboard writes
   await js(s+'.querySelector('+JSON.stringify('[aria-label="Поисковые запросы"] button')+').click()');
   await has('window.testCopied==='+JSON.stringify('"Golden Test Signet|Copper Test Loop"'));
   if(process.env.POA_TEST_SCREENSHOT){
     await js(s+'.scrollIntoView()');
     const clip=await js('(()=>{const b='+s+'.getBoundingClientRect();return {x:b.x+scrollX,y:b.y+scrollY,width:b.width,height:b.height,scale:1};})()');
     const img=await cmd("Page.captureScreenshot",{format:"png",captureBeyondViewport:true,clip});
     await root.writeFile(process.env.POA_TEST_SCREENSHOT,Buffer.from(img.data,"base64"),{flag:"wx"});
   }
   await js(s+'.querySelector("input").click()');assert.equal(await js(s+'.querySelector("li")'),null);
   await js(s+'.querySelector("input").click()');await has(s+'?.querySelectorAll("li").length===3');
   mode="sold";await has(s+'?.innerText.match(/No confirmed|нет подтверждённых/i)!=null');
   assert.equal(await js(s+'.querySelector("[role=img]")'),null);
   mode="partial";await has(s+'?.innerText.includes("100/136")');
   assert.match(await js(s+'.innerText'),/≥8/);
   assert.equal(await js(s+'.querySelectorAll("li").length'),8);
   assert.equal(await js(s+'.querySelector("[role=img]")'),null); // even if stale map boxes are supplied
   await js(s+'.querySelector("li button").click()');
   await has('window.testCopied==="Sample Item 0"');
   mode="unknown";await has(s+'?.innerText.match(/Waiting for a fresh|Нужен свежий/i)!=null');
   assert.equal(await js(s+'.querySelector("li")'),null);
   console.log("PASS /overlay > Stash: age, cached map never shown, manual batch copy, toggle, sale, 8/100/136 partial, manual name copy, unknown");
 }finally{ws?.close();proc.kill();srv.closeAllConnections();srv.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;});
