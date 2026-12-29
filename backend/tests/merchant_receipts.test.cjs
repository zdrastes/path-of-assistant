const assert = require("node:assert/strict");
const test = require("node:test");
const {readRows} = require("../../merchant-extension/receipts.js");
const item = {id:"abcd", name:"Ring", league:"Standard", baseType:"Iron Ring"};
const price = {amount:2, currency:"exalted"};
const row = {time:"2025-01-02T03:04:05Z", price, item};
test("Sale uses the receipt reference and includes crafting and desecration rolls", () => {
  const gear={...item,frameType:2,craftedMods:["+50 to maximum Life"],desecratedMods:["+25 to Strength"]};
  const sale=readRows([{...row,item:gear,item_id:"receipt"}],"Standard").rows[0];
  assert.equal(sale.id,"receipt");
  assert.deepEqual(sale.details.mods,["+50 to maximum Life","+25 to Strength"]);
});
test("Sales retain rune stats and curse immunity without sending sockets or private data",()=>{
  const gear={...item,frameType:2,runeMods:["+12% to Fire Resistance"],implicitMods:["Immune to Curses","You can apply an additional Curse"],note:"private"};
  const sale=readRows([{...row,item:gear}],"Standard").rows[0];
  assert.deepEqual(sale.details.mods,[]);
  assert.deepEqual(sale.details.rune_mods,["+12% to Fire Resistance"]);
  assert.deepEqual(sale.details.implicit_mods,["Immune to Curses","You can apply an additional Curse"]);
  assert.equal(sale.details.rune_lines,1);
  assert(!JSON.stringify(sale).includes("private"));
});
test("Only selected comparison fields leave the page for both sales and listings", () => {
  const gear = {...item, frameType:2, corrupted:true, ilvl:65, sockets:[{id:"not sent"},{}], explicitMods:[{description:"+90 to maximum Life"}],
    fracturedMods:["+30 to Strength"], implicitMods:["Has 2 Charm Slots", "+20 to Strength"],
    grantedSkills:[{name:"Charge",id:"private"}, {description:"Strike",other:"private"}],
    extended:{dps:45.5, aps:1.75, block:34, spirit:20, ward:30, account:"private", ar:-1}, note:"not sent"};
  const listing = {indexed:row.time, account:{name:"seller"}, price};
  for (const seller of [null, "seller"]) {
    const result = readRows([{...row, item:gear, listing}], "Standard", seller).rows[0];
    assert.deepEqual(result.details, {rarity:"rare", corrupted:true, level:65, sockets:2,
      mods:["+90 to maximum Life", "+30 to Strength"], implicit_mods:["Has 2 Charm Slots", "+20 to Strength"],
      rune_mods:[], granted_skills:["Charge","Strike"], stats:{dps:45.5, aps:1.75, block:34, spirit:20, ward:30}});
    assert.ok(!JSON.stringify(result).includes("private"));
  }
  assert.ok(!readRows([{...row, item:{...gear, identified:false}}], "Standard").rows[0].details);
});
test("Normalize receipt and ignore unrelated fields, offers, buys and other leagues", () => {
  const result = readRows([{...row, ignored:true}, {...row,direction:"buy"},
    {...row,item:{...item,league:"Other"}}, {item,listing:{price}}], "Standard");
  assert.deepEqual(result, {rows:[{id:"abcd",name:"Ring",base:"Iron Ring",amount:2,currency:"exalted",sold:1735787045}],skipped:1});
});
test("Only observe this seller and retain indexing separately", () => {
  const listing = {indexed:1735787045000, account:{name:"seller"}, price};
  const rows = [{item,listing}];
  assert.equal(readRows(rows,"Standard","other").rows.length,0);
  assert.equal(readRows(rows,"Standard","seller").rows[0].indexed,1735787045);
});
test("Skip malformed sales without defaulting price or timestamp", () => {
  assert.equal(readRows([null, {}, {...row,time:null}, {...row,price:{amount:-1,currency:"exalted"}}],"Standard").skipped,4);
});
