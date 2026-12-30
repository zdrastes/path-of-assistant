import {test} from "node:test";
import assert from "node:assert/strict";
import {merchantSearchBatches} from "../src/lib/merchantSearch.ts";

test("manual searches retain names, escape regex characters and deduplicate",()=>{
  assert.deepEqual(merchantSearchBatches([{name:"Кольцо света"},{name:"A.B+"},{name:"Кольцо света"}]),[
    {text:'"Кольцо света|A\\.B\\+"',count:2}
  ]);
});
test("split into short manual batches without guessing unnamed items",()=>{
  const names=["A".repeat(23),"B".repeat(23),"C".repeat(23),"D".repeat(60),"","bad\"name","bad\nname"];
  assert.deepEqual(merchantSearchBatches(names.map(name=>({name}))),[
    {text:'"'+names[0]+"|"+names[1]+'"',count:2},{text:names[2],count:1}
  ]);
  assert.ok(merchantSearchBatches(names.map(name=>({name}))).every(q=>q.text.length<=50));
});
