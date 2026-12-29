import {test} from "node:test";
import assert from "node:assert/strict";
import { opportunities } from "../src/lib/finishing.ts";

const item = {base:"Ring", rarity:"magic", mods:["+18 to Strength"], level:61,
              league:"A", corrupted:false, currency:"exalted", amount:1};
const offer = {rolls:{"+# to strength":18, "+# to maximum life":98},ex:5};
const sample = {base:"Ring",rarity:"rare",offers:[offer,offer,offer]};
const scan = (items, samples=[sample], recipes=[])=>opportunities(items, {samples,recipes},"A");

test("same base, retained rolls and a single sample of three",()=>{
  assert.equal(scan([item])[0].option.ask,5);
  for(const bad of [{corrupted:true},{league:"B"},{mods:["+8 to Strength"]},{rarity:"unique"},{amount:8}])
    assert.equal(scan([{...item,...bad}]).length,0);
  const thin={...sample,offers:[offer,offer]};
  assert.equal(scan([item],[thin,thin]).length,0);
});
test("match a known route by base, rarity, level and modifiers",()=>{
  const recipe = {...item, units:["regal"],margin:2};
  assert.equal(scan([item],[],[recipe])[0].option.recipe.margin,2);
  assert.equal(scan([{...item,level:45}],[],[recipe]).length,0);
  assert.equal(scan(Array(2000).fill(item)).length,2000);
});
