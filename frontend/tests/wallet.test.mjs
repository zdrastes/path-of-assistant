import test from "node:test";
import assert from "node:assert/strict";
import {allowance} from "../src/lib/wallet.ts";
test("whole-item risk uses the lower balance and previous attempts",()=>{
  const w={lower_ex:18,reserve:10,spent:{}},risk={base:1,cost:.5,exposure:1.5};
  assert.equal(allowance(w,"x",risk).left,1.6);
  assert.equal(allowance(w,"x",risk).decision,"within");
  w.spent.x=.5;
  for(let i=0;i<2;i++)assert.equal(allowance(w,"x",risk).decision,"limit");
  assert.equal(allowance(w,"x").decision,"unknown");
  assert.equal(allowance({...w,reserve:18},"x",risk).left,0);
  assert.equal(allowance({...w,reserve:18},"x",risk).decision,"funds");
  assert.equal(allowance({...w,spent:{x:null}},"x",risk).decision,"unknown");
});
