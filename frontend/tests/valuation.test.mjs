import test from "node:test";
import assert from "node:assert/strict";
import {branch} from "../src/lib/routeTree.ts";
import {estimateStash, rewards,reprice} from "../src/lib/stashPricing.ts";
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

test("repricing protects new offers, uses integer prices and requires evidence for delisting",()=>{
  const now=1800000000,item={indexed:now-3600,currency:"exalted"}, rates={regal:.5};
  assert.equal(reprice(item,{ask:5,market:2},rates,now).action,"keep");
  item.indexed-=86400;
  assert.equal(reprice(item,{ask:5,market:2.5},rates,now).amount,5);
  assert.equal(reprice(item,{ask:1,market:2},rates,now).action,"raise");
  item.indexed-=7*86400;
  assert.equal(reprice(item,{ask:.5},rates,now).action,"review");
  assert.equal(reprice(item,{ask:.5,market:.5},rates,now).action,"remove");
});

test("interactive chain stops on miss and blocks a second magic prefix",()=>{
  const groups=[["p","life",1],["s","strength",1],["p","armour",2]];
  const pool={p:0,s:0,tiers:groups,groups,costs:{transmute:1,aug:2},rarity:"normal"};
  const first={unit:"transmute",goal:0};
  assert.deepEqual(branch(pool,false,[first]).options[0].goals,[1]);
  const result=branch(pool,true,[first,{unit:"aug",goal:1}]);
  assert.equal(result.maximum,3);
  assert.equal(result.cost,1.5);
  assert.equal(result.chance,.25);
  assert.equal(result.rows[0].fail,.75);
  assert.equal(result.options.length,0);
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
