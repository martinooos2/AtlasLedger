"""Build a portable Atlas Ledger folder from the prepared Windows environment."""
import argparse
from importlib.metadata import distribution
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image, ImageDraw

from atlas.price_pack import PRICE_DIR, PUBLIC_PRICES


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build" / "portable"
NAME = "Atlas Ledger"
EXAMPLES = ("calibration", "loot_test", "grotto_test", "fortress_test",
            "mire_test", "crop_test", "market", "tabs")
GUIDE = """Atlas Ledger 0.22.3   |   Windows

Open and exit

Double-click Atlas Ledger.exe. The dashboard opens in its own Edge window
or in your default browser if Edge is unavailable. No terminal is needed.
Restore a minimized dashboard from the Windows taskbar. Closing the window
leaves the scanner running. Look for the compass in the system tray by the
clock. Click the up arrow if Windows hides it.

Click the compass to reopen the dashboard, or right-click it and choose
Open Atlas Ledger. To stop the app use Exit in the dashboard or right-click
the compass and choose Exit Atlas Ledger.

Updating an existing installation

Use Exit in each running copy, extract the release into a new folder and
open Atlas Ledger.exe. Keep your old folders as backups. If prompted,
select the older installations to copy, choose which profile to open and
click Import & open. Start fresh skips the import. You can import later.

Stash > Profiles lets you switch profiles or find a missing installation.
Paste the path to its folder or its local subfolder and click Find folder.
Save any Farming edits before switching. Each import keeps a separate
history, settings and custom prices. Learned items are shared across
profiles. Your next upgrade will reopen the last profile automatically.

Set up your stash

1. Open PoE 2 in windowed or borderless mode, at least 720 pixels high.
   Enter your hideout, clear the stash search and move off items.
2. Use Stash > Sync, pick your affinity tabs, then choose Start sync.
   Open each selected tab or page in PoE 2 and press F8 on each one.
   Ritual, Essence and Currency work both inside and outside folders.
   F8 reads only the visible stash tab, even with Auto-scan off. The game
   also receives F8. Switching tabs alone never triggers a scan.
3. Check the F8 checklist for missed tabs. Done syncing means every
   chosen layout has a fresh reading. Sync is a checklist. It leaves
   Auto-scan and inventory tracking unchanged.
4. Stash > Scan log lists each capture. Currency, Fragments, Abyss, Delirium,
   Ritual, all five RUNE pages, GEM, Essences, Breach and Expedition have values.
   Standard, Quad and Tablets show layout estimates only.

Stash > Tabs

Saved stash pages reopen automatically with their original scan times.
Press F8 on changed pages to refresh them. Restoring a saved page does
not create new map loot.

Clear stash data asks for confirmation before removing the active
profile's stash readings and temporary stash previews. This resets
checklist progress. Inventory, map loot, learned items, sessions, prices
and settings stay intact. If a wealth session is running, scan the
relevant stash tabs again before closing it.

Click a tab name to isolate it or check several tabs to combine them.
Edit synced tabs changes local names and colors. Use Review a tab for
corrections. Search by item name or open Filters for category, price
status, minimum total in div and Group by tab. Click prices to override
unit rates. Check item rows to change the selected total.

The … menu at the end of the toolbar includes Import scans, Watch folder,
Export selected CSV and Use saved prices. Imports and Watch folder record
inventory only. Sell prepares a local list you can copy or download.
Nothing is posted to the game.

Choose Fragments in Sync, then open the Fragments page inside your fragment
tab. F8 scans just the visible stash. Stash > Tabs > Fragments shows its
subtotal. Use Stash > … > Refresh Fragments + Breach prices to update
poe.ninja quotes for both tabs. The Tablets and Trials pages are
separate. Refresh both tabs after transferring a stack between them.

Add Breach and Expedition to your Sync checklist. Open Breach > Catalysts
and press F8 for regular and refined catalysts and the three slots above
them. Wombgifts are excluded. Open Expedition and press F8 for Verisium,
alloys, crests, Fluxes, Sagas, Triskelions and the logbook slot. Use Stash
> … > Refresh Expedition prices to check league prices. You can price
unquoted Sagas manually.

The app includes dated public prices for Conquerors of Wraeclast.
Your saved quotes and manual prices take priority over these estimates.
Use Stash > … > Refresh Essence prices for updated poe.ninja values.
Turn on Use saved prices to apply them to existing readings. If Quantity
says Review, confirm the count before the stack contributes to wealth.

Open the Abyss tab in game and press F8 for a stash-only scan. If you have
a saved Sync checklist, select Abyss there to include it. Choose Abyss
in Stash > Tabs for its subtotal. Use Stash > … > Refresh Abyss prices for
bones, omens and Kulemak's Invitation. The last quotes work offline. Click
an unpriced item’s price cell to set a manual price in Divine Orbs.

Use Stash > … > Refresh socket & jewel prices to update poe.ninja prices for
runes, soul cores and idols in Conquerors of Wraeclast. Enable Use saved
prices. Each stack needs to be worth at least 3 Chaos before grouping.
Manual item prices override this cutoff. Items without a quote can be
priced by hand.

In Sync, check RUNE > All five pages. In your hideout open the socketable
tab, click the five icons from left to right and press F8 on each page.
These are Runes, Kalguuran Runes, Soul Cores, Idols and Ancient Augments.
Click RUNE in Stash > Tabs for their combined value or pick one page.
F8 updates only the visible page. An empty page clears its own balance.

The Heart of the Well estimate uses the general uncorrupted poe.ninja
price. There is no separate quote for unidentified copies. Check the icon
and red slot background. Uncertain matches need manual review.

Wealth uses current rates for recorded holdings. Choose Growth, Total or
Hourly. Pick a period ending at the latest reading or an active session.

Track map loot automatically

Auto-scan remembers your choice in Stash or the tray menu. Active means
PoE 2 has focus and Client.txt confirms your hideout. It checks the
English Stash title up to four times per second. Automatic inventory reads
pause when you leave, switch windows or the log cannot confirm your area.
After each map, open the stash with your inventory visible. Auto-scan
reads only your inventory on opening. Deposit your loot and leave the
stash open about a second. The app saves the remaining inventory for
comparison on your next visit. Closing too quickly can miss a change.

Stash > Snapshots remembers your view. Map loot groups readings by map.
View counts appear above the list. Select a timestamp and value on the
left to see the items. Choose All inventory scans for repeats and readings
after unloading, or Changes only for increases and decreases. No manual
session or F8 is needed. Opening the stash triggers the inventory scan.

Each stack counts once when first seen. Only increases count in the same
slot. Deposits add nothing. Moving items between slots can make them look new.
For GEM, choose Gem Level sorting and scroll to the top. Clear filters or
select Uncut, then press F8. Only level 20 Uncut Skill and Spirit Gems
(XX) count.
Choose Stash > … > Refresh GEM + Conquerors prices to update sell estimates
from poe.ninja and the PoE2Economy estimate for Mark of Silas. Verify
low-volume prices before selling. Manual prices take priority.

Use the … beside a snapshot to pin, rename, merge into the previous loot
snapshot or delete it. Original readings remain intact. Add or edit items
with positive quantities for gains and negative quantities for costs.
Filters can separate gains from costs. Export to strategy opens a Farming
draft. Check duration and costs before saving.

Breakdown shows category totals in Divines or signed percentages of the
sum of absolute category totals. Toggle the cumulative loot graph in the
toolbar's … menu.

Automatic sessions and biggest drops

The desktop app uses local PoE 2 area log entries to identify maps. Open
the stash within ten minutes of returning to your hideout. Expedition
logbooks and boss islands count as maps. Earlier inventory scans can be
linked when the area transitions are still in the recent game log. Repeated
readings share one map snapshot. Choose Sessions to inspect your maps and
biggest drops. Click a ranked stack to open its snapshot. All time covers
available map history. There is no automatic charge for running a map.

Tracking settings controls the idle timeout (10 minutes initially) and
supplies to exclude. Scroll of Wisdom and Omen of Amelioration are excluded
from map loot by default. Active time excludes hideout time and pauses after
the Windows idle threshold. Without a readable log, timing is estimated.
Auto-scan controls inventory reads. Exit stops both scanning and map timing.

Review matches

Atlas Ledger includes 14 built-in examples for Essences, tablets and
Tasalio's Rhythm. They work automatically. Your own lessons take priority.
Under Learned items you can inspect these examples or turn them off for
all profiles. Only personal examples go into your library export.

Compare the original slot and its stack digits with the suggested icon and
quantity. New inventory scans, inventory imports and F8 stash scans include
small previews. Scans before 0.20 have no previews. Clear Flagged
only to inspect other matches. Save corrects one slot. Teach also remembers
the icon for future scans. The scanner reads the quantity every time.
Use Learned items > Forget to stop matching an example.

Click a preview to enlarge it. The review cache keeps slot previews up to
64 × 64 pixels. They expire as readings leave the scan history or the
16 MiB cache fills. Teach saves an available thumbnail with the lesson
until you forget it. Imports recover older thumbnails while the previews
are still available. Lessons without thumbnails still work.

In Stash > Review matches > Learned items, choose Export learning library
to save a shareable JSON file. It includes labels, icon signatures, slots
and thumbnails with the stack counts hidden. It excludes scan history,
prices and sessions. Check your custom labels before sharing. Choose
Import learning library for trusted files up to 32 MiB. Imports skip
duplicates and keep your current labels. Forget applies to all profiles.

Measure a wealth session

Open the stash with Auto-scan enabled for an inventory reading. Press F8 on
each stash tab you want to measure. Choose Sessions > Start session.
Repeat those scans at the end. Wealth includes manual stash readings.
Map loot uses inventory only. Tabs first scanned during the session have
no opening balance and stay outside the comparison.

Click Save & end session. If some readings are missing, rescan or confirm
a partial comparison. If no starting location was scanned again, you can
confirm saving just the opening balance and duration. Wealth change and
hourly rate stay unavailable. Click Start session to begin another one
immediately. Discard drops the active comparison without saving it.

Backing up your data

Use Exit, then paste %LOCALAPPDATA%\\AtlasLedger into File Explorer.
Back up this entire private folder, including profiles.json, learning.json
and the profiles subfolder. Each profile has its own review-images cache.
Atlas Ledger never saves full screenshots. Prices are dated estimates.

This build includes local recognition data. Source and component
notices are in _internal\\notices. The game and item artwork belong to
Grinding Gear Games. Atlas Ledger is an independent project.
"""


def build_icon(path):
    """Draw the app's compass mark on a dark tile at Windows icon sizes."""
    tile = Image.new("RGBA", (512, 512))
    draw = ImageDraw.Draw(tile)
    dark, gold = "#171a24", "#efbf74"
    draw.rounded_rectangle((0, 0, 511, 511), radius=106, fill=dark)
    draw.ellipse((91, 91, 421, 421), outline=gold, width=17)
    for dx in (-136, 136):
        draw.line((256 - dx, 120, 256 + dx, 392), fill=gold, width=12)
    for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1)):
        def point(a, b):
            return 256 + a * x - b * y, 256 + a * y + b * x
        draw.polygon([point(218, 0), point(0, 106), point(0, -106)], outline=gold, width=13)
        draw.polygon([point(206, 0), point(26, 44), point(26, -44)], fill=gold)
    draw.ellipse((211, 211, 301, 301), fill=dark, outline=gold, width=16)
    tile.save(path, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])


def notices(folder):
    folder.mkdir(parents=True)
    for name in ("LICENSE", "LICENSE-EXCEPTION"):
        shutil.copyfile(ROOT / name, folder / name)
    shutil.copyfile(ROOT / "vendor/README.md", folder / "TrueDiv.md")
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", folder / "Python.txt")
    for package in ("numpy", "opencv-python", "Pillow", "pyinstaller"):
        dist = distribution(package)
        for item in dist.files or []:
            if item.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")) and ".." not in item.parts:
                target = folder / package / item
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dist.locate_file(item), target)
    # Include the matching code and build instructions. Never include player files.
    with ZipFile(folder / "Atlas Ledger source.zip", "w", ZIP_DEFLATED) as archive:
        for path in source_files():
            archive.write(path, path.relative_to(ROOT))


def price_files():
    # Allowlist these individually. Never include a player's whole price folder.
    for name in PUBLIC_PRICES:
        yield PRICE_DIR / (name + ".json")


def source_files():
    """Keep local settings, arbitrary root scripts and cached assets out of the source ZIP."""
    yield from price_files()
    for name in (".gitignore", "app.py", "build_windows.py", "setup_data.py",
                 "Start Atlas Ledger.cmd", "README.md", "requirements.txt", "requirements-build.txt",
                 "LICENSE", "LICENSE-EXCEPTION", "templates.sha256.json", "supplemental-templates.json",
                 "forgemark-templates.json", "starter-items.json", "vendor/README.md"):
        yield ROOT / name
    for pattern in ("atlas/*.py", "tests/*.py", "vendor/truediv/*.py",
                    "web/*.css", "web/*.js", "web/index.html", "web/mark.svg"):
        yield from sorted(ROOT.glob(pattern))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--examples", action="store_true", help="Include sample readings, rates and tab labels.")
    args = parser.parse_args()
    dest = args.out.resolve() / NAME
    if dest.exists():
        parser.error(f"{dest} already exists. Use --out with a new parent to protect any saved sessions.")
    assets = ("web", "data", "supplemental-templates.json", "forgemark-templates.json", "starter-items.json")
    if not all((ROOT / path).is_file() for path in ("data/cache/catalog.json",
                                                   "data/supplement/ravens-reflection.webp",
                                                   "data/supplement/breachstone.png",
                                                   "data/supplement/bat-idol.webp",
                                                   "data/supplement/soul-core-of-vizoma.png",
                                                   "data/supplement/uncut-spirit-gem-20.png",
                                                   "data/supplement/seviras-first-signet.webp",
                                                   "data/supplement/crimson-copper.webp",
                                                   "data/supplement/mark-of-silas.webp",
                                                   "data/supplement/amanamus-gaze.png")):
        parser.error("Install recognition data with setup_data.py --forgemarks --idols --jewels --fragments first.")
    BUILD.mkdir(parents=True, exist_ok=True)
    icon = BUILD / "atlas.ico"
    build_icon(icon)
    command = [
        sys.executable, "-B", "-m", "PyInstaller", "--onedir", "--windowed", "--noupx",
        "--name", NAME, "--log-level", "WARN", "--icon", str(icon),
        "--add-data", f"{icon}{os.pathsep}.",
        "--hidden-import", "atlas.tray", "--hidden-import", "atlas.wealth",
        "--specpath", str(BUILD), "--workpath", str(BUILD / "work"),
        "--distpath", str(dest.parent),
    ]
    for asset in assets:
        target = asset if (ROOT / asset).is_dir() else "."
        command.extend(["--add-data", f"{ROOT / asset}{os.pathsep}{target}"])
    for path in price_files():
        command.extend(["--add-data", f"{path}{os.pathsep}{path.parent.relative_to(ROOT)}"])
    env = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(BUILD / "config"))
    subprocess.run([*command, str(ROOT / "app.py")], cwd=ROOT, env=env, check=True)
    local = dest / "local"
    local.mkdir()
    if args.examples:
        for name in EXAMPLES:
            fixture = ROOT / "local" / (name + ".json")
            if fixture.is_file():
                shutil.copyfile(fixture, local / fixture.name)
    (dest / "Getting started.txt").write_text(GUIDE, encoding="utf-8")
    notices(dest / "_internal" / "notices")
    print(dest / (NAME + ".exe"))


if __name__ == "__main__":
    main()
