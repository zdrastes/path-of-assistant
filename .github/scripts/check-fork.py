"""Fail closed if a merge or package drops the fork's critical integration points."""
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
CHECKS = {
    "backend/app/main.py": ["_appraise_sale", "merchant_router", "expected_release=release_url", "craft_prompt",
                            'return {"scheduled": False}'],
    "backend/app/updater.py": ['GITHUB_REPO = "zdrastes/path-of-assistant"', '"sale_history."'],
    "backend/overlay_app.py": ["HOTKEY_APPRAISE", "VK_E", "HOTKEY_DISMISS", "set_show_mini_hud",
                               "HOTKEY_PROFIT", "_deliver_item("],
    "backend/app/craft_profit.py": ["async def profit_plan", "estimate_routes("],
    "backend/app/build_guide.py": ["parse_pob_guide(", "_passive_targets("],
    "frontend/src/components/EquipmentPaperdoll.tsx": ["uploadPoBGuide("],
    "backend/app/overlay_state.py": ["show_mini_hud"],
    "backend/game_watcher.py": ["def watch(", "def set_enabled(", "event_exists(GAME_SERVER, signal=True)"],
    "backend/game_server.py": ["workspace_opened", "game_watcher.GAME_SERVER"],
    "backend/app/item_sale.py": ["calibrate(", "reconcile("],
    "backend/app/merchant_learning.py": ["def calibrate("],
    "backend/app/craft_plan.py": ["def craft_prompt", "craft_potential("],
    "frontend/src/components/ChatInterface.tsx": ["<CraftPanel", "<SaleHistory", "sale.workspace_history"],
    "frontend/src/components/CraftPanel.tsx": ["useCraftPlan", "streamChat("],
    "frontend/src/lib/settings.ts": ["https://github.com/zdrastes/path-of-assistant"],
    "frontend/src/components/ComparisonCard.tsx": ["<ItemSaleSection", "<JewelSocketList"],
    "frontend/src/components/OverlayHUD.tsx": ["Alt+E", "sale.history_tab", "<CraftPanel", "craft_for_sale", "show_result"],
    "merchant-extension/worker.js": ["backgroundSync(", "chrome.offscreen.createDocument", "https://pathofexile2.com",
                                     "temporaryHistory("],
    "merchant-extension/sync.html": ["trade.js", "receipts.js"],
    "merchant-extension/trade.js": ["checkSession()", "accountTag("],
    "backend/tests/test_overlay_window.py": ["test_alt_e_triggers_a_single_fresh_copy_only_in_poe"],
    "backend/tests/test_merchant_learning.py": ["test_parallel_appraisal_uses_ledger"],
}


def check(read, tag):
    for path, markers in CHECKS.items():
        text = read(path).decode("utf-8")
        for marker in markers:
            if marker not in text:
                raise SystemExit(f"Missing fork integration in {path}: {marker}")
    main = read("backend/app/main.py").decode("utf-8")
    match = re.search(r'^\s*version="(\d+\.\d+\.\d+)",', main, re.M)
    if not match or (tag and tag != "v" + match[1]):
        raise SystemExit("Incorrect version for release")
    if "schedule_update_on_close(" in main:
        raise SystemExit("Automatic update on close must stay disabled")


if __name__ == "__main__":
    tag = sys.argv[1] if len(sys.argv) > 1 else None
    check(lambda path: (ROOT / path).read_bytes(), tag)
    if len(sys.argv) > 2:
        with zipfile.ZipFile(sys.argv[2]) as archive:
            check(lambda path: archive.read("PathOfAssistant/" + path), tag)
            archive.getinfo("PathOfAssistant/frontend/out/overlay.html")
            if archive.testzip() or any(
                re.search(r"(^|/)(\.env($|\.)|\.venv/|sessions\.db|data/sale_history\.|app_settings\.json|pob_builds/)", name)
                and not name.endswith(".env.example") for name in archive.namelist()
            ):
                raise SystemExit("Unsafe or damaged package")
    print("Fork integration checks passed")
