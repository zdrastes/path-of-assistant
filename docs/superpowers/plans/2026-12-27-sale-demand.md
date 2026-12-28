# 24-hour sale appraisal implementation plan

**Goal** — assess the competitiveness of each whole-orb quote without extra trade or model calls.

**Architecture** — keep the existing parallel Codex, price check and currency tasks. Join anonymous offer comparisons and local outcomes in a deterministic 24-hour assessment.

**Stack** — FastAPI, local JSON, Next.js and pytest.

1. Cover an outclassed crossbow, equal prices, sparse stats, stale asks, mixed currencies and no quotes in backend/tests/test_sale_demand.py. Add listing roll summaries in tools/trade_price.py and tier scoring in sale_demand.py. Use item_sale.py to reconcile AI fit with the evidence.
2. Exercise outcome validation, replacement, reset, persistence, unqualified and withdrawn listings. Add a same-site endpoint in main.py, atomic storage in sale_history.py and parallel reads. Restrict feedback to comparable prices in one league and equipment group.
3. Add outlook and outcome types, localized wording, tier badges and a price/time editor in the overlay. Run pytest and both static builds. Verify early results in both orders, sale feedback and narrow screens in isolated Chromium.
4. Stage against installed sources. Verify backup hashes, update the idle local app and check live assets and history without changing user entries.

## Review focus

Guard against sparse matches, unknown exchange rates, duplicate feedback, misleading certainty and extra network calls. Removed listings are censored. Under 24 hours without a sale is inconclusive. Keep the existing history limit.
