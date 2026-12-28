"""Build the optional local table from an offline ExilePact2 crafting-helper snapshot."""
import json
import sys
from pathlib import Path

DEFAULT = Path(__file__).resolve().parents[1] / "data" / "craft_weights.local.json"


def compile_weights(root):
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    updated = read("weight-overrides.json")
    overrides = {(r["class"], r["variant"], r["mod"], r["tier"]): r for r in updated["rows"]}
    bases, classes = {}, {}
    for entry in read("index.json")["classes"]:
        name = entry["class"]
        if name == "Jewels":  # different affix limits
            continue
        data = read("classes/" + name.lower().replace(" ", "-") + ".json")
        if data["class"] != name:
            raise ValueError(name)
        for base in data["bases"]:
            label = base["name"]
            group = name + ":" + base["variant"]
            bases[label] = group if bases.get(label, group) == group else None
        for mod in data["mods"]:
            if mod["section"] != "normal" or len(mod["family"]) != 1:
                continue
            for variant, tiers in mod["tiers"].items():
                group = name + ":" + variant
                for tier in tiers:
                    value = tier["weight"]
                    row = overrides.get((name, variant, mod["id"], tier["tier"]))
                    if row:
                        if row["poe2db"] != value or (value > 1 and not row.get("patch")):
                            raise ValueError((name, mod["id"], tier["tier"]))
                        value = row["weight"]
                    if not isinstance(value, int) or value <= 1 or not tier["name"]:
                        continue
                    classes.setdefault(group, []).append([
                        mod["kind"][0], tier["name"], tier["ilvl"], mod["family"][0], value,
                        bool(row and row.get("estimate")), tier["values"]])
    return {"schema": 1, "source": updated["source_note"], "bases": bases, "classes": classes}


if __name__ == "__main__":
    path = Path(sys.argv[1])
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT
    result = compile_weights(path)
    result["license"] = Path(sys.argv[3] if len(sys.argv) > 3 else path.parents[2] / "LICENSE.md").read_text(encoding="utf-8")
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_text(json.dumps(result, separators=(",", ":")) + "\n", encoding="utf-8")
    print(len(result["classes"]), "pools,", sum(map(len, result["classes"].values())), "tiers")
