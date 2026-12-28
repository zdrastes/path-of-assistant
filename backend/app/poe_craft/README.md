# PoE-Craft integration

## Optional local weights

For personal, non-commercial use, a separate local snapshot can supply the ordinary modifier pools reconciled by [ExilePact2](https://github.com/S-Borkowski/ExilePact2/blob/c2749373144ed2d7a659d680dbb4b73f959d39d7/docs/crafting-helper/weight-comparison.md) from PoE2DB and Craft of Exile 2 patch 1.0.1.1. Review the [upstream terms](https://github.com/S-Borkowski/ExilePact2/blob/c2749373144ed2d7a659d680dbb4b73f959d39d7/LICENSE.md) before importing. Run `python backend/scripts/import_craft_weights.py /path/to/ExilePact2/apps/crafting-helper/data` from the repository root and restart the backend. The generated `backend/data/craft_weights.local.json` contains the source notice and upstream license, is ignored by Git and stays on the local machine. This repository does not ship that dataset.

The local pool takes precedence for matching bases. The importer skips placeholders, records estimates separately and checks each override against its original tier. Only an unambiguous affix match can contribute to the calculation. Genesis Tree exclusives are filtered from standard orb rolls. Coverage counts matched eligible tiers and does not guarantee in-game odds. Missing or estimated weights preclude a positive investment recommendation.

## Bundled fallback

The ordinary affix data comes from [YacineBedd/PoE-Craft at b8aecd3](https://github.com/YacineBedd/PoE-Craft/tree/b8aecd31f15e10987344466bde6010dfb31b2fdb) under the [MIT license](LICENSE). The upstream project extracts modifier weights from PoE2DB. No browser scripts or third-party services run during appraisal.

Run `python backend/scripts/import_poe_craft.py /path/to/PoE-Craft` from the repository root to reproduce the compact table from that Git revision. To update the snapshot, review any schema changes and game rules, change the pinned revision, regenerate, and verify the probability fixtures.

The Python implementation in `../craft_odds.py` follows PoE-Craft's eligible and addRandom rules. It joins the installed PoB2 base and rollable tiers with the snapshot by class, defence tag, side, affix name and level. The class override wins over the default. Ambiguous tiers and uniform placeholders have no trusted weight. Partial results condition on known tiers only and cannot recommend investment. Rune-modified items and unresolved occupied families do not receive odds.

An ordinary Transmutation, Augmentation, Regal or Exalted roll draws one affix. Alchemy on a normal base draws four. Each draw excludes occupied families and respects the current side limit. Cached enumeration combines equivalent outcomes and counts overlapping resale targets once. It assumes no omens, catalysts, special crafting mechanics or modified currency. These probabilities model the imported data, not verified server-side rates.

Each attempt consumes a fresh input and one orb. Expected return uses comparable asking prices for priced outcomes, zero revenue for other outcomes, and subtracts the input and material costs. Already rolled items also show a scenario where misses retain the original value. Neither scenario predicts the chance of an actual sale.

For ordinary rare equipment, the separate replacement comparison models a [Chaos Orb](https://poe2db.tw/us/Chaos_Orb) alone or with Sinistral/Dextral Erasure. It assumes equally likely removals among eligible affixes. Only removal is restricted by the omen. The new draw uses the pool after removing the selected affix, including all open sides. The displayed probability is for that exact removal and one specified target. Other outcomes count as zero revenue. Estimates require complete weights, matching retained rolls and at least three same-base offers. Ritual prices are cached per league and converted using their reported primary currency. No crafting is automated.
