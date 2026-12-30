import test from "node:test";
import assert from "node:assert/strict";
import { findAdvice, matchingCraft } from "../src/lib/findAdvice.ts";
const market={plans:{market:{amount:1,currency:"regal"}}};
const quick={chance:"low",wins:0,trials:3};
const data={verdict:"downgrade",deltas:{character:{}},
  sale:{market,decision:"skip",outlook:{sample:10,tiers:{quick}}}};
const route={ev:2,conditional:false};
test("high demand or a sale at one regal outweighs a low quick-sale tier",()=>{
  for (const tier of [{wins:1},{chance:"high"}]) {
    const sale={...data.sale,outlook:{sample:10,tiers:{quick,market:tier}}};
    assert.equal(findAdvice({...data,sale}),"market");
  }
});
test("hero and guide protect valuable items, profitable crafts beat direct sales",()=>{
  assert.equal(findAdvice({...data,verdict:"upgrade"},route),"hero");
  assert.equal(findAdvice({...data,goal_fit:{percent:80}},route),"guide");
  assert.equal(findAdvice({...data,sale:{...data.sale,decision:"list"}},route),"craft");
  assert.equal(findAdvice({...data,sale:{...data.sale,margin:4}}),"checkCraft");
  assert.equal(findAdvice({...data,sale:{...data.sale,craft:{status:"base"}}},{...route,conditional:true}),"checkCraft");
  assert.equal(findAdvice({...data,verdict:"upgrade",deltas:{character:{attack_unavailable:true}}}),"try");
});
test("vendor requires demand evidence, checked gear and an actual quote",()=>{
  assert.equal(findAdvice(data),"vendor");
  for (const override of [{market:{}},{market:{...market,saved_age:5}},{pending:true},
    {outlook:{sample:9,tiers:{quick}}},{price_reason:{sales:1}},{market:{...market,error:"rate_limited"}}])
    assert.notEqual(findAdvice({...data,sale:{...data.sale,...override}}),"vendor");
  assert.notEqual(findAdvice({...data,deltas:{}}),"vendor");
});
test("craft identity excludes old results, modified gear, other profiles and leagues",()=>{
  const card={forItem:"abc\r\n100 life",forProfile:"s",league:"L",calculatedAt:1,alternatives:{rows:[route]}};
  assert.equal(matchingCraft(card,"abc\n100 life","s","L",20),card);
  for(const args of [["abc\n101 life","s","L",20],[card.forItem,"x","L",20],[card.forItem,"s","A",20],[card.forItem,"s","L",300001]])
    assert.equal(matchingCraft(card,...args),undefined);
});
