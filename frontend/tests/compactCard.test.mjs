import {test} from "node:test";
import assert from "node:assert/strict";
import {firstOperation,saleSummary} from "../src/lib/compactCard.ts";

const sale={market:{plans:{market:{amount:1,currency:"regal"}},price:{listings:7}},
  outlook:{pick:"market",tiers:{market:{chance:"low",probability:0,trials:5,wins:0}}}};

test("the selected price carries its own observed demand, including zero",()=>{
  assert.deepEqual(saleSummary(sale,true),{chance:"≈ 0%",evidence:"За сутки продано 0/5",estimate:false});
  assert.equal(saleSummary({...sale,market:{...sale.market,saved_age:60}},true).estimate,true);
});

test("a local or fallback price never borrows a tier's probability",()=>{
  assert.equal(saleSummary({...sale,price_reason:{local:true}},true).chance,"мало данных");
  assert.equal(saleSummary({...sale,outlook:{...sale.outlook,pick:"quick"}},true).chance,"мало данных");
});

test("show only the first operation and any required omen",()=>{
  const units=["transmute","aug","regal"];
  assert.deepEqual(firstOperation({units}),["transmute"]);
  assert.deepEqual(firstOperation({units:["omen-prefix","chaos","exalted"]}),["omen-prefix","chaos"]);
  assert.deepEqual(firstOperation({kind:"tree",unit:"aug",units}),["aug"]);
});
