import {test} from "node:test";
import assert from "node:assert/strict";
import {place} from "../src/lib/stashPricing.ts";

const item={x:0,y:0,w:1,h:1,offer_id:"a",match:"matched"};
const map={seen:100,grid:["#.","..",".."],items:[item]};
const ask=new Map([["a",4]]);
test("free slot, stale preview and one-piece relocation beat delisting",()=>{
  assert.equal(place(map,1,1,6,ask,101).action,"free");
  assert.deepEqual(place(map,2,3,6,ask,221),{action:"estimate"});
  assert.deepEqual(place({...map,historical:true},1,1,6,ask,101),{action:"estimate"});
  assert.equal(place({...map,grid:["#.#","..#","..#","###","##."]},2,3,6,ask,101).action,"move");
});
test("replace only an identified piece when the rectangle fits and revenue improves",()=>{
  assert.equal(place(map,2,3,4,ask,101).action,"hold");
  assert.equal(place(map,2,3,6,ask,101).benefit,2);
  assert.equal(place({...map,items:[{...item,match:"ambiguous"}]},2,3,6,ask,101).action,"hold");
  assert.equal(place({...map,grid:[".#.",".#.",".#."]},2,3,6,ask,101).action,"hold");
});
