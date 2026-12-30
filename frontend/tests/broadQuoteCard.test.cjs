// Render the real card in Node without starting an app, importing game data, or fetching.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const ts = require("typescript");
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");

const source = path.resolve(__dirname, "../src");
const resolve = Module._resolveFilename;
Module._resolveFilename = function (id, ...args) {
  return resolve.call(this, id.startsWith("@/") ? path.join(source, id.slice(2)) : id, ...args);
};
for (const suffix of [".ts", ".tsx"]) {
  require.extensions[suffix] = (mod, filename) => mod._compile(ts.transpileModule(fs.readFileSync(filename, "utf8"), {
    compilerOptions: {module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2022,
      esModuleInterop: true}, fileName: filename
  }).outputText, filename);
}
const { default: ItemSaleSection, VisiblePrice } = require("../src/components/ItemSaleSection.tsx");

test("actual sale and compact cards do not promote the contested median", () => {
  const market = {broad:true, converted:true, reference_issue:"lower_quotes", plans:{}, quick_sale:null,
    price:{currency:"exalted",min:50,max:352.36,median:352.36,listings:8},
    lower_quotes:{currency:"chaos",min:5,max:10,count:2},
    screened:20, incompatible:12, total:3168, reliability:{sellers:8}};
  const sale = {decision:"check",pending:false,market,price_reason:{local:false,count:8,sellers:8,wide:true,weak:true}};
  const html = renderToStaticMarkup(React.createElement(ItemSaleSection,{sale,locStat:s=>s}));
  assert.match(html, /No reliable price/);
  assert.match(html, />Listings<\/span>/);
  assert.doesNotMatch(html, />Local estimate</);
  assert.match(html, /data-lower-quotes="true"[^>]*>Lower-priced comparable offers · 5–10 chaos · Sellers: 2 · not a sale price/);
  assert.match(html, /352\.36 exalted/); // descriptive median remains in evidence
  assert.doesNotMatch(html, /data-target=|data-outlook|data-discount/);
  const compact = renderToStaticMarkup(React.createElement(VisiblePrice,{sale,ru:true}));
  assert.match(compact,/Нет надёжной цены/);
  assert.match(compact,/5–10 chaos/);
  assert.doesNotMatch(compact,/352\.36|data-visible-price=|24h chance|шанс за 24/);
});

test("actual compact card still renders a legitimate tight market price", () => {
  const sale={decision:"check",pending:false,market:{plans:{market:{amount:1,currency:"divine"}},
    price:{currency:"divine",min:1,max:1,median:1,listings:8},broad:true,reliability:{sellers:8}}};
  const compact=renderToStaticMarkup(React.createElement(VisiblePrice,{sale,ru:false}));
  assert.match(compact,/1 divine/);
  assert.match(compact,/Broad listings/);
  assert.doesNotMatch(compact,/No reliable price/);
});
