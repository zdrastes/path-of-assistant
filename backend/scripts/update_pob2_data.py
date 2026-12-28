"""Refresh the copies of Path of Building 2's game data that we ship in data/.

    tree.json          passive tree
    weapon_bases.json  damage, crit and speed of every weapon base
    pob2_version.txt   the PoB2 release they come from

The app prefers the user's own PoB2 when that is at least as new (``app/pob_data.py``), so these
files matter for people without PoB2 or with an old one. They come from PoB2's release branch.

Usage, from backend/:
    python -m scripts.update_pob2_data
"""

from __future__ import annotations

import io
import json
import re
import sys
import tarfile
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.pob_data import (  # noqa: E402
    _MANIFEST_VERSION_RE,
    _TREE_DIR_RE,
    DATA_DIR,
    VERSION_PATH,
    _numbers,
    _tree_problem,
    parse_weapon_bases,
)
from app.pob_tree import merge_previous, normalize_tree  # noqa: E402

ARCHIVE_URL = "https://codeload.github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/tar.gz/refs/heads/master"
_WANTED_RE = re.compile(r"^[^/]+/(manifest\.xml|src/TreeData/[^/]+/tree\.json|src/Data/Bases/[^/]+\.lua)$")


def _download() -> dict[str, str]:
    """{path in the repository: text} of the files we need."""
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        resp = client.get(ARCHIVE_URL)
        resp.raise_for_status()
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(resp.content), mode="r:gz") as tar:
        for member in tar:
            match = _WANTED_RE.match(member.name)
            if match and member.isfile():
                files[match[1]] = tar.extractfile(member).read().decode("utf-8")
    return files


def main() -> int:
    files = _download()
    version = _MANIFEST_VERSION_RE.search(files["manifest.xml"])[1]

    tree_path, bases_path = DATA_DIR / "tree.json", DATA_DIR / "weapon_bases.json"
    trees = {p.split("/")[2]: text for p, text in files.items() if p.startswith("src/TreeData/")}
    tree_version = max((v for v in trees if _TREE_DIR_RE.match(v)), key=_numbers)
    shipped = json.loads(tree_path.read_text(encoding="utf-8"))
    tree = merge_previous(normalize_tree(json.loads(trees[tree_version]), tree_version), shipped)
    if problem := _tree_problem(tree, shipped):
        raise SystemExit(f"The new tree looks wrong ({problem}); nothing was written.")

    bases: dict[str, dict] = {}
    for path, text in files.items():
        if path.startswith("src/Data/Bases/"):
            bases.update(parse_weapon_bases(text))
    if len(bases) < 300:
        raise SystemExit(f"Only {len(bases)} weapon bases found; nothing was written.")

    tree_path.write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8", newline="\n")
    bases_path.write_text(
        json.dumps(dict(sorted(bases.items())), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    VERSION_PATH.write_text(version + "\n", encoding="utf-8", newline="\n")
    print(f"PoB2 {version}: tree {tree_version} with {len(tree['nodes'])} nodes, {len(bases)} weapon bases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
