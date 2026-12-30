# Atlas Ledger

Atlas Ledger is a local Path of Exile 2 stash and farming tracker for Windows and Linux (Steam Proton). It reads visible game panels and imported screenshots with TrueDiv's offline inventory engine. The dashboard connects to 127.0.0.1 and needs no game account.

[Build from source](#development) · [Package the Windows app](#portable-windows-build) · [Source layout](#source-layout) · [License](#license)

Version 0.22.3 reads the current 32-slot Idols page, including Bat Idol, and the previous 31-slot layout. It includes [Linux support](#linux) from [PR #1](https://github.com/martinooos2/AtlasLedger/pull/1). Both source and Windows builds include offline price snapshots. Auto-scan tracks inventory only. Press **F8** to refresh a stash tab.

The source tree includes the Windows capture code and tray, the recognition engine, the dashboard, packaging scripts and tests. Setup retrieves the separate recognition assets. Your profiles stay on this computer under your user account.

## Start here

1. Double-click **Atlas Ledger.exe** in the portable folder. The dashboard opens in its own Microsoft Edge window without a terminal. If Edge is unavailable, the dashboard opens in your default browser.
2. In **Stash**, use the left sidebar to switch between **Tabs** for current holdings and **Snapshots** for loot per scan. Select **My scans** for your own data. **Test scans** shows optional examples.
3. If you minimize the dashboard, restore it from the Windows taskbar. Closing the dashboard leaves the app running. Find the compass in the system tray by the clock. Click the up arrow to reveal hidden icons if needed.
4. Click the tray icon or right-click it and select **Open Atlas Ledger** to reopen the dashboard. To stop the app and scanner completely, select **Exit** in the dashboard or right-click the icon and select **Exit Atlas Ledger**.

### Update a portable installation

1. Use **Exit** in each running copy, extract the new ZIP into a fresh folder and open **Atlas Ledger.exe**. Keep the old folders as backups.
2. On the first launch, Atlas Ledger checks the app folder, nearby releases and common Desktop, Downloads, Documents and OneDrive locations for older ledgers. If it finds one, scanning waits for you to choose. Select the folders you want to copy, choose **Profile to open** and click **Import & open**. **Start fresh** leaves the old folders available for later.
3. Each selected folder becomes a separate profile with its own scans, snapshots, sessions, prices and preferences. The app combines the lessons from all selected folders. Existing examples take priority. If two incoming lessons disagree, the chosen profile goes first, then the remaining folders in selection order.
4. To import later or switch histories, use **Stash → Profiles**. Paste the full path to an older installation folder or its `local` folder and click **Find folder** if needed. Use a local copy with files available offline. Each source path can be imported once. Save any Farming edits before switching.

Future releases use the last profile automatically for the same Windows account. You can move the app folder or delete the extracted copy after exiting. Keep the separate [profile data](#data-on-this-computer) backed up.

### Scan while playing

1. Enable **Auto-scan** in **Stash** or the tray menu for inventory tracking. The Windows app remembers your choice. **Active** means PoE 2 is focused and its local `Client.txt` confirms a hideout. **Paused** means the app is waiting for focus or a verified hideout. **Off** disables automatic inventory reads.
2. After each map, open the stash with your inventory visible. Auto-scan checks the English Stash title and reads only your inventory on opening. Deposit the loot, then keep the stash open for about a second so it can record the remaining inventory.
3. To update a stash balance, open that tab in PoE 2 and press **F8**. F8 reads only the visible stash tab, even with Auto-scan off. The game also receives F8, so check your key bindings. Changing tabs alone never triggers a scan.
4. For several tabs, use **Stash → Sync**, choose your layouts and click **Start sync**. Open each selected tab or page and press **F8** on each one. Sync is a checklist. It leaves inventory tracking and the Auto-scan switch unchanged.
5. **F8 checklist** shows progress for new readings only. **Done syncing** means every selected layout has a fresh reading. **Stash → Scan log** lists each capture.

### Game capture troubleshooting

Keep PoE 2 in focus, using windowed or borderless mode at least 720 pixels high. Auto-scan looks for the English Stash title and the inventory grid. Clear the stash search field and move the pointer off items. Overlays and exclusive fullscreen can interfere with capture. You can also import screenshots.

If capture stops, check the status in Stash. Click back into the game if it lost focus. For a covered scan area, hide floating windows or overlays. If Windows clips the scan area, keep the full game on one monitor. Screens with different sizes can stay connected.

Automatic inventory reads pause when you leave the hideout, switch windows or the game log cannot confirm your area. Re-enter your hideout if needed. F8 remains a manual stash-only shortcut. Closing the dashboard leaves the tray app running.

### File imports

File imports work independently of live capture. Open **…** at the end of the **Stash** toolbar. **Import scans** accepts PNG or JPEG files up to 32 MiB. You can also drop files or paste a screenshot. Use the complete 12 × 5 inventory grid at its original size with dividers visible. Imports and **Watch folder** record only inventory, even with a stash tab visible. Use **F8** in game to refresh a stash balance. A direct file comparison in **Farming** stays separate from these readings.

**Watch folder** in Edge or Chrome reads new or modified PNGs and JPEGs from your chosen directory. The watcher skips existing files, waits for the file to settle and stops when the page closes or you click **Stop watching**. Import times can be longer in background tabs. Check the import count when returning to the app.

## Tabs and item values

In **Stash → Tabs**, click a tab name to isolate it or combine locations with their checkboxes. Clear **Inventory** for stash alone. Use **Edit synced tabs** for local names and colors. **Review a tab** lets you correct the latest personal reading.

The app saves each F8 reading in the active profile. It restores the last usable balance for each layout on startup, including tabs you scanned empty. If a reading is missing from the scan log, Atlas Ledger checks the matching file in `stash/`. Restoring a page keeps its original scan time and adds no map loot. Refresh changed tabs with **F8** after moving items.

**Clear stash data** asks for confirmation before removing saved stash readings, previous stash balances and temporary stash previews from the active profile. This stops any checklist in progress and clears its completion marks. Inventory, map loot, learned examples, prices, settings, active and saved sessions, and other profiles stay intact. The total may still include inventory. Scan the relevant tabs again before closing an active wealth session.

Search by item name or open **Filters** for category, price status and minimum total in div. **Group by tab** organizes holdings by location. Click column headings to sort, check item rows to change **Selected total**, or click a price to override the unit rate.

**… → Export selected CSV** downloads a spreadsheet-ready list. **Sell** prepares a local list of positively priced items with an optional discount. Copy it or download it as CSV. Atlas Ledger never posts a sale.

The **Wealth** graph values recorded holdings at current rates. **Growth** shows cumulative changes from a baseline. **Total** shows holdings over time. **Hourly** groups changes by local clock hour and needs two readings. Select a period from 15 minutes to 30 days, **All time**, or **Session** during a wealth session. Hover over the line to inspect values.

The tracker keeps one balance per recognized layout and cannot distinguish two tabs of the same layout by name. It cannot read unopened tabs. After transfers, refresh both locations to avoid double counting.

| Location | Available in this build |
| --- | --- |
| Character inventory | 12 × 5 grid, icon matches and stack counts |
| Currency | Fixed slots and some flexible slots. Flexible rows can show a count while the name awaits review. These rows have no value until confirmed |
| Fragments | 20 fixed slots, including splinters, boss fragments and larger items. Select the Fragments page in game. Trials are unsupported |
| Breach | The Catalysts page has 13 regular and 13 refined catalysts plus three fragment slots. Wombgifts are excluded |
| Expedition | 31 slots for a logbook, four Sagas, two Triskelions, three types of Verisium, four crests, 13 alloys and four Fluxes |
| Abyss | 21 fixed slots covering bones, Kulemak's Invitation and eight omens. Empty sockets with dim icons are skipped |
| Delirium | Liquid stacks, including Ancient variants, and the Simulacrum Splinter slot. Temporary crafting slots are skipped |
| Ritual | Omen stacks. Equipment sockets excluded |
| GEM | Level 20 Uncut Skill Gems and Uncut Spirit Gems, one per visible XX icon |
| RUNE | 225 fixed slots across Runes, Kalguuran Runes, Soul Cores, Idols and Ancient Augments |
| Essences | Four grades in the outer banks, including Haste and Alacrity. Ambiguous matches flagged |
| Standard and Quad | Estimated occupied cells, which can include multi-cell gear |
| Tablets | Estimated number visible on the current page. No use counts or mod valuation |

This build was calibrated on 3440 × 1440 images with a keyboard and mouse layout. Geometry scales with window height. Other native resolutions, custom scaling and different UI modes still need real examples. The specialist readers expect the tab positions shown in the calibration set. If a reader rejects the layout, use an original full-window screenshot. Below 1080p the specialist counters require manual verification. Gear affixes and hidden item details cannot be inferred reliably from icons.

## Automatic sessions and biggest drops

The desktop app reads area transitions from the local PoE 2 Client.txt. It uses map names, instance identifiers and times to combine repeat visits. No chat is saved. Map timing continues while the dashboard is closed. Auto-scan controls inventory capture. Exit the app to stop both.

Open the stash within ten minutes of returning to the hideout, before unloading. A stop of up to five minutes in town or a side area can precede the hideout. The clock stops when you leave the map. A deposit ends the loot reading for that visit. Repeated openings after the first three minutes stay outside map loot. **Sessions** shows the map, time played, loot and hourly rate. Map openings without a reading show **No snapshot**. Click a map or a ranked drop to see its snapshot. **Biggest drops** ranks the top ten priced item stacks per map, using the current rates. Today starts at local midnight and This week starts on Monday. All time covers the available tracked map history. Multiple pickups of the same item on one map appear together.

Active time covers map areas only. It excludes time in the hideout and side areas. **Tracking settings** sets the idle threshold, initially ten minutes. A gap that long between maps starts a separate session on the next entry. Within a map, time past the threshold on the Windows idle timer is paused while the app runs. No input contents are recorded. With no readable game log, automatic openings with loot provide estimated runs and times. There is no automatic deduction for waystones, tablets or consumables.

**Stash → Tracking settings** also controls supplies excluded from loot in every inventory slot. Scroll of Wisdom and Omen of Amelioration are selected initially. Click × to count one again. These exclusions leave total wealth and raw readings intact.

## Review matches

Open **Stash → Review matches** or select the review link in a snapshot. Click the original slot on the left to enlarge it. Compare its artwork and stack digits with the suggested catalog icon and quantity. These previews are available for new inventory scans, inventory screenshot imports and **F8** stash scans. For scans made before 0.20 or previews that have expired, use the row and column to locate the slot in game.

The percentage is icon similarity. **Flagged only** shows unresolved slots, low similarity and uncertain counts. Clear it to check a match that looks wrong even though it scored highly. Unresolved slots have no value until identified.

Enter the item and quantity. **Save** corrects this slot. **Teach** also saves a compact visual signature locally so later matches can reuse the name. The count is read again every time. An unknown quantity still needs review. Stash examples require the same layout and slot. Inventory examples can move. Only new, readable single-slot scans have signatures. **Learned items → Forget** stops future matching without reversing saved corrections. A manually edited snapshot has its own item list.

### Back up or share learned items

The app automatically uses the 14 built-in examples in [starter-items.json](starter-items.json) for ten Essence slots, three tablets and Tasalio’s Rhythm. Each example contains an item label, an icon signature, a thumbnail with the count area masked and, for Essences, a fixed stash slot. The scanner still reads quantities separately. Examples help recognize items and supply no price or quantity. Your own lessons take priority. You can turn off **Use built-in examples** in **Learned items** for all profiles. Exports contain only your personal library.

Open **Stash → Review matches → Learned items**. **Teach** keeps a separate copy of the slot thumbnail when available. It stays with the lesson after a scan expires. Migration recovers previews still present in the old cache. If a preview is already gone, the learned signature still works. **Forget** removes the example and its saved thumbnail from all profiles.

- **Export learning library** downloads a JSON file with item names, recognition signatures, panel and slot details, and available thumbnails with the stack-count area masked. Check any custom labels before sharing. The file excludes full screenshots, scan IDs and times, profile paths, scan history, prices, balances and sessions.
- **Import learning library** accepts a trusted Atlas Ledger library up to 32 MiB. Review the count and confirm. Existing matches win, duplicates are skipped and a missing thumbnail can be restored for the same label. Importing affects future recognition. Past readings keep their saved values.

## Snapshots

Open **Stash → Snapshots** or **Sessions → View snapshots**. Select a timestamp and value on the left to inspect that snapshot's items. **Map loot** is the default and hides repeats and deposits. Each view shows its count and the app remembers your choice. A shortcut shows newer stash openings when the current view hides them. Expedition logbooks such as [Stagnant Basin](https://poe2db.tw/us/Stagnant_Basin) and the four Expedition boss islands have their own named rows. An upgrade can match existing scans to transitions still present in the recent portion of Client.txt. **All inventory scans** includes repeats and deposits. **Changes only** shows quantity changes in either direction. **Latest** selects the newest matching row.

Opening the stash triggers the scan. Entering the hideout alone does not. The first reading counts recognized inventory once. Each later reading compares each slot against the preceding inventory scan. A stack growing from 7 to 10 adds 3. Keeping it, shrinking it or depositing it adds nothing. Stash balances stay out of loot totals.

**After dump** records the remaining inventory once the grid settles after a removal. Closing the stash or switching windows sooner uses the last visible grid if the change was sampled. Closing too quickly can miss the final move. Moving items between slots can make them look new. Manual items without saved positions count in full. Partial estimates omit unresolved stacks and unpriced items.

Repeat readings in a visit share one snapshot. Returning to the same map after unloading can add more loot to that snapshot. Check **All inventory scans** for individual readings and unlinked hideout visits. Where a map is identified, duration uses active map time. Otherwise the summary uses the preceding scan. **Breakdown** groups values by item category. **Percentage** divides each signed category total by the sum of absolute category totals. Use **…** on the toolbar to toggle the cumulative loot graph.

Use **Filters → Change** to show gains or costs. Choose **Add item** or the row actions to edit the snapshot. Positive quantities add revenue and negative quantities add costs. **Export to strategy** opens a **Farming** draft. Review the items, duration and costs before saving.

The **…** beside a snapshot lets you pin, rename, merge into the previous loot snapshot or delete the entry. These changes leave the original scans and future slot comparisons intact.

Each Uncut Skill or Spirit Gem needs both matching artwork and a readable XX. Lower levels, cut gems and support gems stay outside the GEM valuation. Each signet counts once per inventory slot.

## Wealth sessions

1. Finish moving items, open the stash with Auto-scan enabled and press **F8** on each stash tab you want to measure. Check your inventory, stash counts and prices in **My scans**.
2. In **Sessions**, optionally enter a name and click **Start session**. The app keeps the latest usable inventory and stash readings as opening balances, including tabs hidden by display filters. These readings survive a restart.
3. At the end, reopen the stash with Auto-scan enabled and press **F8** on the same tabs. These manual balances count toward total wealth. Map loot uses inventory readings only. Tabs first scanned after the start have no opening balance and stay outside the comparison.
4. Click **Save & end session**. If some locations still have their opening readings, rescan them or confirm a partial comparison. If none were refreshed, you can explicitly confirm saving just the opening balance and duration. Wealth change and hourly rate stay unavailable. Missing prices and uncertain counts can also make a result partial.
5. Click **Start session** to begin another session immediately. Choose **Discard** instead of saving if you want to drop an active comparison.

The app totals each item across the tracked inventory and stash before comparing quantities. For example, 10 Divine Orbs in Currency plus 2 in inventory changing to 12 in Currency and none in inventory gives a change of zero. Spending reduces wealth. Purchases, sales and transfers to untracked locations can also affect the change. Atlas Ledger values both balances with the same rates at the time you finish. Later rate changes leave saved results intact.

## Prices and single-panel farming

### GEM and Conqueror drops

Select **GEM** in **Stash → Sync**. In the hideout, sort the GEM stash by **Gem Level** and scroll to the top with the level 20 section visible. Clear all filters or select **Uncut**. Move the mouse away from items and press **F8**. Only visible level 20 Uncut Skill and Spirit Gems count. Rescan after clearing any tooltips.

The inventory and the two flexible rows of the Currency tab support Sanguar Resin, Thread and Oil, three grades each of iron, hide and gold, Raw Bloodstone, all four Bloodvials, all three Sevira's Signets and Mark of Silas. The 3c socketable minimum does not apply to these drops or gems.

Choose **Stash → … → Refresh GEM + Conquerors prices** for the [poe.ninja exchange](https://poe.ninja/poe2/economy/conquerorsofwraeclast/uncut-gems) estimates in Divines from UncutGems, Forgemarks and Fragments. Mark of Silas uses the [PoE2Economy currency table](https://poe2economy.com/economy/conquerors-of-wraeclast/currency/). Check low-volume estimates before selling. If that table is unavailable, the last verified Mark estimate keeps its original date. A missing quote stays unpriced. Both gem quotes must validate before the main price list is replaced. Prices are cached for ten minutes. Manual prices take priority.

### Fragments

In the hideout, open your Fragment tab, click the **Fragments** page and press **F8**. An existing Sync checklist keeps its selections, so tick **Fragments** once to include it. Click **Stash → Tabs → Fragments** for the subtotal. Use **Edit synced tabs** to give it the same label as in game. **Farming** compares two Fragments readings. The Tablets and Trials pages never replace your Fragments balance.

Choose **Stash → … → Refresh Fragments + Breach prices** to update the [poe.ninja Fragments](https://poe.ninja/poe2/economy/conquerorsofwraeclast/fragments) and Breach exchange quotes. The app requests public rates without sending your scans. It caches prices for ten minutes and keeps saved quotes if a feed fails. Turn on **Use saved prices** to apply them. Manual prices take precedence. The socketable threshold applies only to socketables.

The same item can occupy separate stacks in different tabs. Rescan both locations after transfers. Kulemak's Invitation uses the newest verified quote from either the Abyss or Fragments refresh. An existing wealth session only compares tabs scanned before its start.

### Breach and Expedition

Tick **Breach** and **Expedition** in **Stash → Sync** to add them to an existing checklist. In the hideout, open **Breach → Catalysts** and press **F8**, then open **Expedition** and press **F8** again. View each subtotal in **Stash → Tabs**. Dark placeholder icons count as empty. A conflicting icon or uncertain quantity goes to review.

**Refresh Essence prices** checks [poe.ninja Essences](https://poe.ninja/poe2/economy/conquerorsofwraeclast/essences) for Conquerors of Wraeclast. Saved prices apply to existing readings, including stacks worth less than 3c. If a quantity says **Review**, the Price column shows the known unit price and the total waits for you to confirm the count. Custom prices take priority.

**Refresh Fragments + Breach prices** covers catalysts, Breach Splinters, Breachstones and Breachlord Sac. **Refresh Expedition prices** checks the [Expedition](https://poe.ninja/poe2/economy/conquerorsofwraeclast/expedition), [Verisium](https://poe.ninja/poe2/economy/conquerorsofwraeclast/verisium) and Fragments feeds. Shared Triskelions use the most recent verified price. A Saga without a league quote remains unpriced until a quote appears or you click its price and enter a manual value in Divines. The app uses the saved Chaos conversion for amounts below one Divine.

### Abyss

Open your Abyss tab in game and press **F8**. In an existing installation, select **Abyss** in the **Sync** checklist if you want to include it there. Choose the tab under **Stash → Tabs** for a subtotal. F8 updates holdings without adding map loot. **Farming** supports comparisons of two Abyss readings.

Choose **Stash → … → Refresh Abyss prices** to update [bones](https://poe.ninja/poe2/economy/conquerorsofwraeclast/abyssal-bones), [omens](https://poe.ninja/poe2/economy/conquerorsofwraeclast/omens) and Kulemak's Invitation from the poe.ninja exchange in Conquerors of Wraeclast. The app requests three public feeds on demand, without sending scans or account details. It reuses quotes for ten minutes and keeps the previous cache if a feed fails. Enable **Use saved prices** for the quotes to apply. Abyss uses the quoted Divine value per unit, including small stacks. Unquoted items stay visible and can be priced manually. Your overrides apply across panels.

### Socketables and jewels

Choose **Stash → … → Refresh socket & jewel prices** to fetch [poe.ninja exchange prices](https://poe.ninja/poe2/economy/conquerors-of-wraeclast/runes) for runes, soul cores and idols in Conquerors of Wraeclast. The app requests those three exchange categories, the Abyss feed for the four Gazes, and unique jewels by league without sending scans or account details. It keeps the previous cache if a feed fails. Turn on **Use saved prices** to apply the quotes. A first refresh works even without a separate market file.

The inventory reader checks the artwork and red slot background for **Heart of the Well (Unidentified)**. Ambiguous matches need review. The **est.** marker uses the general uncorrupted [poe.ninja listing](https://poe.ninja/poe2/economy/conquerorsofwraeclast/unique-jewels/heart-of-the-well-diamond) because the source has no separate unidentified quote. A failed jewel lookup keeps any previous estimate. Manual overrides take priority.

Automatic pricing includes a socketable stack worth **at least 3 Chaos** at the full quote before display rounding. Six runes at 0.5c each qualify. Two separate stacks of three do not. Smaller stacks stay visible with a **Below 3c** label. Map loot uses just the newly added quantity in each slot. A manual item price overrides this cutoff. The quote uses poe.ninja's Chaos conversion and the ledger uses your active Chaos rate to express the result in Divines.

Choose **Sync → RUNE · All five pages** or select individual pages. If you have an older saved checklist, add the new pages there. Start sync, open your stash in the hideout and press **F8** on each selected page. The five icons from left to right open Runes, Kalguuran Runes, Soul Cores, Idols and Ancient Augments. Each press refreshes only the visible page. On Idols, both the seven-socket and older six-socket second rows are detected automatically. After a source upgrade, rerun `python setup_data.py --idols` to install the Bat Idol template.

In **Stash → Tabs**, click **RUNE** for the combined balance or a page name for its stacks. The counter shows how many pages have a saved reading. A new reading replaces only that page, including when it is empty. The combined balance is a shortcut and contributes no extra value to wealth sessions. Map loot stays inventory-only.

Three pairs of Ancient Runes share icons. Their dedicated positions on the Kalguuran page distinguish the pairs. Inventory matches for those icons require review. A recognized item without a traded price can be priced manually.

When local rates are available, **Stash → … → Use saved prices** toggles the dated estimate. There is no background price refresh. Enter overrides in Divine Orbs per item. For example, 50 units per div means 0.02 div each. Clear an override to restore its saved rate. Unit prices also apply to test scans. Unpriced or unconfirmed items stay out of the subtotal.

In **Farming**, choose one panel and take the first reading before the run. Start the timer or enter the duration in minutes. Take the second reading before moving your loot elsewhere. You can use two files directly or choose earlier readings from the dropdowns. **Use last two scans** selects the last two imported readings for this panel in import order. It does not infer a map boundary. Check the times shown in the dropdowns.

Review uncertain stacks, verify the number of runs, enter total costs in div, uncheck transfers and save. Resolve uncertain entries or confirm a partial estimate. A missed starting balance can inflate a gain. Test scans cannot be saved as income. **Sessions → Farming runs** lists saved comparisons separately from wealth sessions and can export filtered history as JSONL.

### Optional mixed loot examples

These controls appear only when local test readings are installed. The public source excludes player readings and screenshots.

When the optional test data is installed, open **Farming** and select **Rearranged**. The first two readings have the same recognized quantities. A movement label such as R5 C1 → R4 C8 shows the row and column of a stack before and after the move. Choose **Inventory cleared** for the last two readings. **Empty → loot** uses the last screenshot as a hypothetical empty starting balance for the first one. This illustrates inventory value only. The screenshots do not establish which items were picked up during a map.

Choose **Hidden Grotto**, **Fortress**, **Mire** or **Inventory crop** in Stash for separate holdings examples, or select an example in Farming for a hypothetical comparison with the empty inventory. The examples start with Scrolls of Wisdom and Omens of Amelioration unchecked because they appear across the images. Change the **Count as loot** boxes to test your assumptions. This setting only applies to those example buttons. For actual farming, use a real before scan and enter your costs.

Mire and Inventory crop each include a Lavish Wombgift. The number in the lower corner indicates level. The reader counts a single gift per occupied cell. A manual rate applies across levels of that type, so check the price before saving. Unknown rates remain blank. The Currency stash is separate from the inventory comparison.

The inventory reader uses an extra colour check on Delirium liquids. It keeps an uncertain bottle's visible count for review and leaves its identity and price blank. It groups multi-cell equipment and separates recognized gear, waystones, tablets and skill gem artwork under **excluded from pricing**. The exclusions cover known appearances. New artwork can still need review. Add a stack in the editor to account for a missed item.

- The reader totals stacks by item identity before taking the difference. Moving or splitting a stack within a panel gives no gain.
- Revenue sums positive, included gains with prices. A decrease is visible in the comparison. Charge costs manually, including consumed tablets and waystones, once.
- Net profit equals revenue less session costs. Div per hour equals net times 60 divided by minutes. The history average uses total net divided by total hours.
- Transfers between panels and purchases can look like income. Exclude these or adjust the comparison before saving. A partial result indicates missing rates. Saved records keep the exact rates used.

## Data on this computer

Exit Atlas Ledger before backing up **`%LOCALAPPDATA%\AtlasLedger`**. This private folder contains `profiles.json` with the active profile and original import paths, plus `learning.json` with the shared lessons and their thumbnails. The table lists files relative to each `profiles\<id>` folder.

| File | Purpose |
| --- | --- |
| `scans.json` | Main scan history and corrections. Keeps the latest 100 events, the latest 100 inventory readings with their preceding slot counts and the latest usable reading for each older layout |
| `review-images/` | Private cache of slot previews up to 64 × 64 pixels. Previews expire when the scan leaves the history or the cache reaches 16 MiB |
| `auto_scan.json` | Your Auto-scan preference after changing it in the app or tray menu |
| `tracking.json` | Saved idle threshold and exclusions |
| `map_history.json`, `idle.json` | Area timings and observed pause intervals |
| `inventory_history.json` | Compact item and position records as older inventories rotate out of scans.json. Excludes icon signatures and stash contents |
| `inventory.json` | Latest inventory reading, including scan ID, time and stacks |
| `stash/<kind>.json` | Latest usable snapshot per layout. Filenames use currency, fragments, breach, expedition, gems, abyss, delirium, ritual, runes, kalguuran, soulcores, idols, ancient, essence, standard, quad or tablets. A layout-only reading may have no item list |
| `tabs.json`, `tab_colors.json` | Local labels and colors from Edit synced tabs |
| `snapshots.json` | Pinned, named, edited and merged snapshots, plus deletion markers. Saved snapshots can outlast the rolling scan history |
| `sync.json` | Supported layouts selected for the last sync |
| `active_session.json` | Opening balances for the active wealth session. Cleared when you finish or cancel |
| `sessions/<id>.json` | One file per saved wealth session. Sessions saved without a new reading have no measured change |
| `farming.jsonl` | One UTF-8 JSON object per saved single-panel farming run. Created on first save |
| `prices.json`, `preferences.json` | Unit price overrides and saved-price preference |
| `market.json` | Optional private rate snapshot with provider, timestamp, source links and rates by catalogue ID |
| `fragment_prices.json` | Last verified Fragments and Breach prices in Divines from poe.ninja |
| `drop_prices.json` | Level 20 gem and Conqueror estimates with a separate dated Mark of Silas quote |
| `expedition_prices.json` | Last verified Expedition tab prices in Divines from poe.ninja |
| `essence_prices.json` | Last verified Essence prices in Divines from poe.ninja |
| `abyss_prices.json` | Last verified Abyss prices in Divines from poe.ninja |
| `socket_prices.json` | Optional dated poe.ninja quotes and minimum qualifying stack sizes |
| `calibration.json` | Optional test results. Kept apart from personal scans |
| `loot_test.json` | Optional three mixed inventory readings used only in the Farming previews |
| `grotto_test.json`, `fortress_test.json`, `mire_test.json`, `crop_test.json` | Optional examples for Stash and Farming |

The inventory and stash files mirror the latest readings. For a full backup, keep the entire private data folder, including each profile.

The app stores readings and small slot previews locally. It never saves full screenshots. To clear temporary previews, exit Atlas Ledger and delete `review-images/` inside the chosen profile. Taught thumbnails stay in the shared library. Your prices, learned signatures, corrections and session history stay intact. Keep the local data folder private.

While the app runs, the Windows reader checks F8 and the active window. In a verified, focused hideout, Auto-scan checks the stash title up to four times per second. It watches the inventory grid only while the stash is visible. The scanner releases temporary images after use. Crops of imported files can remain in browser memory until the page closes. The app does not read game memory, issue keystrokes or poll the clipboard.

## Source layout

| Location | Purpose |
| --- | --- |
| [app.py](app.py) | Local HTTP server, dashboard API and startup |
| [atlas/](atlas/) | Capture, inventory and stash readers, pricing, storage, sessions and snapshots |
| [atlas/live.py](atlas/live.py) and [atlas/maplog.py](atlas/maplog.py) | Hideout detection and automatic capture |
| [atlas/desktop.py](atlas/desktop.py) and [atlas/tray.py](atlas/tray.py) | Windows desktop launcher and tray menu |
| [web/](web/) | HTML, CSS, JavaScript and SVG served directly by Python |
| [vendor/truediv/](vendor/truediv/) | Adapted offline recognition code and [change notes](vendor/README.md) |
| [setup_data.py](setup_data.py) and the three JSON manifests | Install and verify recognition inputs |
| [tests/](tests/) | Python unit tests, simulated window and log events, and recognition checks |
| [build_windows.py](build_windows.py) | Windows executable, tray icon, runtime assets and source archive |

## Development

Use 64-bit Python 3.12 on Windows. Open PowerShell in the repository root. The dashboard uses plain JavaScript with no separate frontend build.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe setup_data.py --forgemarks --idols --jewels --fragments
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
.\.venv\Scripts\python.exe -B app.py
```

Setup downloads the [pinned TrueDiv archive](https://codeload.github.com/NatanB4/truediv/zip/14c9541ee6a0291dd43a368b8eb852f5bd30670a) and checks recognition data against [templates.sha256.json](templates.sha256.json) and [supplemental-templates.json](supplemental-templates.json). The `--forgemarks` option also fetches Conqueror icons from the game CDN and poe.ninja and verifies them against [forgemark-templates.json](forgemark-templates.json). The `--idols` option verifies four additional poe.ninja idol icons against the supplemental manifest. The `--jewels` option verifies the Heart of the Well icon from the game CDN. The four additional Abyss icons are verified from the same pinned archive. The `--fragments` option adds the three pinned poe.ninja icons for Raven's Reflection and both Triskelions. Ten other fragment icons come from the pinned archive. Eight additional socketable icons come from the pinned archive. The resulting 566 files stay in the ignored `data/` directory. Scanning works offline after setup. Refreshing prices requires internet access.

For offline asset setup, supply the pinned archive, the 21 icons from the Forgemark manifest and the jewel, idol and fragment icons with URLs in the supplemental manifest. Use the original filenames in each folder.

```powershell
.\.venv\Scripts\python.exe setup_data.py "D:\cache\truediv.zip" --forgemark-dir "D:\cache\icons" --idol-dir "D:\cache\idols" --jewel-dir "D:\cache\jewels" --fragment-dir "D:\cache\fragments"
```

Running `app.py` opens the development dashboard in your browser. Use Ctrl+C in the terminal to stop it. Use the packaged EXE for the tray, automatic session timing and Auto-scan enabled by default. The dashboard can still import screenshots in development mode.

The source launcher uses the same Windows profile as the packaged app. Use `python app.py --data-dir local/dev` for an isolated ledger with its own learning library and no migration prompts.

For separate calibration runs use `app.py --data-dir local/calibration-run --calibrate before.png after.png`. This replaces the calibration file in the specified folder.

### Linux

The source launcher also runs on Linux with the game under Steam Proton. It reads the game window through X11, so F8 and Auto-scan work on X11 desktops and for XWayland game windows. No keys or clicks are sent to the game. Install `opencv-python-headless` instead of `opencv-python` on systems without OpenGL libraries.

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python setup_data.py --forgemarks --idols --jewels --fragments
.venv/bin/python -B app.py
```

Atlas Ledger finds `Client.txt` in the Steam libraries of the current user. For another install, start with `--client-log "/path/to/Path of Exile 2/logs/Client.txt"`. The idle timer uses the X screen saver library (`libXss`). The tray icon is Windows-only.

### Prices in source and Docker builds

The seven files in [atlas/price_seeds](atlas/price_seeds) contain public Conquerors of Wraeclast prices from December 20–21, 2026. Atlas Ledger reads them offline to fill missing prices. Your saved quotes and manual prices take priority. Refreshing a price feed writes to your profile and leaves the bundled files alone. There is no automatic price refresh.

If you build your own Docker image, copy the full `atlas/` directory, including `price_seeds/*.json`. Rebuild the image from the updated source and recreate the container with your existing data volume and `--data-dir` setting. Keep the volume separate from the application code. You can mount it empty on first launch. The price pack needs no separate installation.

Enable **Stash → … → Use saved prices** to apply the quotes to existing scans. Quantities marked **Review** still need confirmation. Items without a quote can be priced manually.

## Portable Windows build

The Windows folder includes Python, recognition templates, the dashboard and the same public prices. Move the entire folder together. Personal data stays in your Windows profile.

To build a new folder from a prepared source installation on 64-bit Windows, run these commands from the project directory.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe build_windows.py
& ".\dist\Atlas Ledger\Atlas Ledger.exe"
```

The default destination is `dist\Atlas Ledger`. Use `--out` with another parent directory for a fresh build. The builder leaves existing folders untouched. The executable needs its sibling `_internal` directory. The build includes the matching source under `_internal\notices\Atlas Ledger source.zip`.

### Keeping a public repository clean

Keep the [ignore rules](.gitignore) in place. Review `git status --short` and `git diff --cached --stat` before publishing. Keep `local/`, `data/`, `.venv/`, `build/`, `dist/`, screenshots and game logs private. For a source release, run `git archive --format=zip --prefix=atlas-ledger/ -o atlas-ledger-source.zip HEAD` after committing your changes.

Build from a clean checkout when preparing a Windows package. The optional `--examples` flag is for private previews only. It can copy personal calibration readings, loot examples, tab labels and a market snapshot into the output.

## License

Atlas Ledger code is distributed under [GPL-3.0-or-later](LICENSE), with the [TrueDiv section 7 OpenCV exception](LICENSE-EXCEPTION) extended to this version. The adapted recognition code comes from [TrueDiv](https://github.com/NatanB4/truediv/tree/14c9541ee6a0291dd43a368b8eb852f5bd30670a) by NatanB4 and contributors. See [the dated change and attribution notes](vendor/README.md).

The game belongs to Grinding Gear Games. This project is independent. The code license does not grant rights to redistribute game art or external data. Exclude `data/`, `local/`, personal screenshots and the virtual environment from any source release. Review third-party terms before packaging binaries or datasets.
