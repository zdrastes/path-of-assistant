import test from "node:test";
import assert from "node:assert/strict";
import {chooseRoute} from "../src/lib/craftAlternatives.ts";
test("skip uncertain, expensive and negative paths and pause on an incomplete search",()=>{
  const row={ev:2,cost:3,exposure:13};
  const data={base:10,rows:[{...row,conditional:true,ev:6},{...row,ev:5,exposure:25},row]};
  assert.equal(chooseRoute(data,15,20),row);
  assert.equal(chooseRoute(data,12,20),undefined);
  assert.equal(chooseRoute(data,15,null),undefined);
  assert.equal(chooseRoute({...data,truncated:true},15,20),undefined);
  assert.equal(chooseRoute({...data,rows:[{...row,ev:-1}]},15,20),undefined);
});
