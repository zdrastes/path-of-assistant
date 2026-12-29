import test from "node:test";
import assert from "node:assert/strict";
import {estimateStash, rewards} from "../src/lib/stashPricing.ts";
import {outcome, reveal} from "../src/lib/abyss.ts";

test("expected value counts a failed sale, original value and all costs",()=>{
  const plan=outcome(10,50,5,4,.2);
  assert.equal(plan.net,36);
  assert.equal(plan.loss,-9);
  assert.equal(plan.ev,0);
  assert.equal(plan.threshold,.2);
  assert.equal(outcome(10,50,NaN,4,.2),undefined);
  assert.equal(reveal(1,2,2,true),.9375);
  assert.equal(reveal(0,0,3,false),undefined);
});

test("Russian stack, quantities and unknown reward names",()=>{
  const book=[{name:"Regal Orb",local:"Сфера царей",unit:"regal",ex:.5}];
  const raw="Класс предмета: Валюта\r\nРедкость: Валюта\r\nСфера царей\r\n--------\r\nРазмер стопки: 8/10";
  assert.equal(rewards(raw,book)[0].ex,4);
  assert.deepEqual(rewards("3 x Regal Orb\n5х Сфера царей\nUnknown",book).map(x=>x.ex),[1.5,2.5,undefined]);
});

test("stash compares only compatible known rolls and keeps the asking total separate",()=>{
  const item={league:"L",currency:"regal",amount:2,rarity:"rare",base:"Ring",mods:["+100 to Life"],corrupted:false};
  const data={samples:[{base:"Ring",rarity:"rare",offers:[1,2,3,4].map(ex=>({ex,rolls:{"+# to life":ex===4?120:95}}))}]};
  const result=estimateStash([item,{...item,corrupted:true},{...item,league:"B"},{...item,base:"Belt"}],data,"L",{regal:.5});
  assert.deepEqual(result,[{ask:1,market:2,count:3},{ask:1},{},{ask:1}]);
});
