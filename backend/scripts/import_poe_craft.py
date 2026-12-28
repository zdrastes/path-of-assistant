"""Offline: python scripts/import_poe_craft.py <checkout of YacineBedd/PoE-Craft>."""
import json
import subprocess
import sys
from pathlib import Path

REVISION = "b8aecd31f15e10987344466bde6010dfb31b2fdb"
DEST = Path(__file__).resolve().parents[1] / "app" / "poe_craft"


def main(root):
    def read(name):
        return subprocess.check_output(["git", "show", f"{REVISION}:{name}"], cwd=root).decode("utf-8")

    data = json.loads(read("out/DATA.json"))
    bases = {slug: {b["n"]: b["d"] for b in info["b"]} for slug, info in data["bases"].items()}
    # Only ordinary affixes. 'u' denotes a placeholder uniform weight, not a measured weight.
    mods = [[m["a"], m["g"], m.get("d"), m["c"],
             [[level, name, weight, m.get("w", {}).get(str(tier), {})]
              for tier, level, _, weight, name in m["t"]]]
            for m in data["mods"] if not m.get("u")]
    DEST.mkdir(exist_ok=True)
    (DEST / "LICENSE").write_text(read("LICENSE"), encoding="utf-8", newline="\n")
    output = {"revision": REVISION, "bases": bases, "mods": mods}
    (DEST / "weights.json").write_text(json.dumps(output, separators=(",", ":")) + "\n",
                                       encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
