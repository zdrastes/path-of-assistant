# PoE-Craft integration

The ordinary affix data comes from [YacineBedd/PoE-Craft at b8aecd3](https://github.com/YacineBedd/PoE-Craft/tree/b8aecd31f15e10987344466bde6010dfb31b2fdb) under the [MIT license](LICENSE). The upstream project extracts modifier weights from PoE2DB. No browser scripts or third-party services run during appraisal.

Run `python backend/scripts/import_poe_craft.py /path/to/PoE-Craft` from the repository root to reproduce the compact table from that Git revision. To update the snapshot, review any schema changes and game rules, change the pinned revision, regenerate, and verify the probability fixtures.

The Python implementation in `../craft_odds.py` follows PoE-Craft's eligible and addRandom rules. It joins the installed PoB2 base and rollable tiers with the snapshot by class, defence tag, side, affix name and level. The class override wins over the default. Ambiguous tiers and uniform placeholders have no trusted weight. Partial results condition on known tiers only and cannot recommend investment. Rune-modified items and unresolved occupied families do not receive odds.

An ordinary Transmutation, Augmentation, Regal or Exalted roll draws one affix. Alchemy on a normal base draws four. Each draw excludes occupied families and respects the current side limit. Cached enumeration combines equivalent outcomes and counts overlapping resale targets once. It assumes no omens, catalysts, special crafting mechanics or modified currency. These probabilities model the imported data, not verified server-side rates.

Each attempt consumes a fresh input and one orb. Expected return uses comparable asking prices for priced outcomes, zero revenue for other outcomes, and subtracts the input and material costs. Already rolled items also show a scenario where misses retain the original value. Neither scenario predicts the chance of an actual sale.
