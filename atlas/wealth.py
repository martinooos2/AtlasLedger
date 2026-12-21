"""Inventory loot and separate, combined wealth sessions."""
from collections import Counter
from datetime import datetime, timezone
from uuid import UUID, uuid4

from .ledger import preview
from .panels import TAB_ORDER
from .scans import LocalData, _latest_tabs
from .socket_prices import HEART, market_data


def tab_names(data, changes=None):
    with data.lock:
        names = {k: "" for k in TAB_ORDER}
        saved = data.read("tabs", {})
        names.update({k: saved[k] for k in TAB_ORDER if isinstance(saved.get(k), str)})
        if changes is not None:
            if not isinstance(changes, dict) or set(changes) - names.keys():
                raise ValueError("Invalid stash tab.")
            for kind, label in changes.items():
                if not isinstance(label, str) or len(label) > 48 or not all(c.isprintable() for c in label):
                    raise ValueError("Use up to 48 printable characters for each name.")
                names[kind] = label.strip()
            data.put("tabs", names)
        return names


def _confirmed(item):
    return bool(item.get("id") and not item.get("pending") and item.get("quantity") is not None)


def _reading(scan, panel):
    stacks = [{"id": i["id"], "name": i["name"], "quantity": i["quantity"]}
              for i in panel["items"] if _confirmed(i)]
    return dict(scan_id=scan["id"], when=scan["when"], items=stacks,
                unresolved=len(panel["items"]) - len(stacks),
                unverified=not panel.get("validated", True) and not panel.get("checked"))


def _panels(scans):
    if not scans:
        return {}
    latest = _latest_tabs(scans)
    panels = {}
    for kind in (*TAB_ORDER, "inventory"):
        if kind == "inventory":
            scan = next((s for s in reversed(scans) if s.get("inventory")), None)
            if scan is None:
                continue
            panel = scan["inventory"]
        elif kind in latest:
            scan = scans[latest[kind]]
            panel = scan["tab"]
        else:
            continue
        if "items" not in panel:
            continue
        panels[kind] = _reading(scan, panel)
    return panels


class _PriceBook(dict):
    """Keep automatic stack thresholds separate from the unit prices."""
    def __init__(self):
        super().__init__()
        self.minimums = {}


def _counted(stack, rates):
    return stack["quantity"] >= getattr(rates, "minimums", {}).get(stack["id"], 1)


def _rates(data):
    rates, provider = _PriceBook(), "Manual"
    market = market_data(data)
    sockets = None
    if market and data.read("preferences", {}).get("market", True):
        rates.update(market["rates"])
        provider = " · ".join(str(market[k]) for k in ("provider", "title", "as_of") if k in market) or "Saved prices"
        if market.get("bundled_as_of"):
            provider += " · Bundled fallback " + market["bundled_as_of"]
        if market.get("forgemarks_as_of"):
            provider += " · Forgemarks " + market["forgemarks_as_of"]
        if drops := market.get("drops"):
            provider += " · GEM + Conquerors · poe.ninja " + drops["as_of"]
            if drops.get("mark"):
                provider += " · Mark of Silas · PoE2Economy " + drops["mark"]["as_of"]
        for key in ("abyss", "fragments", "expedition", "essence"):
            if market.get(key):
                label = "Fragments + Breach" if key == "fragments" and market.get("breach") else key.capitalize()
                provider += f" · {label} · poe.ninja " + market[key]["as_of"]
        sockets = market.get("sockets")
        if sockets:
            provider += " · Socketables ≥3c/stack · poe.ninja " + sockets["as_of"]
    overrides = data.read("prices", {})
    if overrides and rates:
        provider += " + manual overrides"
    rates.update(overrides)
    if sockets:
        for key, quote in sockets["chaos"].items():
            if key in overrides:
                continue
            if rates.get("chaos", 0) > 0:
                rates[key] = quote * rates["chaos"]
                rates.minimums[key] = sockets["minimums"][key]
            else:
                rates.pop(key, None)
    if sockets and sockets.get("heart"):
        provider += " · Heart of the Well (generic estimate) " + sockets["heart"]["as_of"]
        if HEART not in overrides:
            if rates.get("chaos", 0) > 0:
                rates[HEART] = sockets["heart"]["chaos"] * rates["chaos"]
            else:
                rates.pop(HEART, None)
    return rates, provider


def _item_prices(stacks, rates):
    prices = {i["id"]: rates[i["id"]] for i in stacks if i["id"] in rates}
    for item in stacks:
        if item["name"] == "Divine Orb":
            prices[item["id"]] = 1
    return prices


def _comparison(data, baseline, current):
    # Keep the set of locations fixed. A newly discovered tab is existing
    # wealth with no starting reading, so never count it as a windfall.
    before = baseline["panels"]
    after = {k: current.get(k, p) for k, p in before.items()}
    stale = [k for k in before if before[k]["scan_id"] == after[k]["scan_id"]]
    new = [k for k in current if k not in before]
    unverified = [k for k in before if before[k]["unverified"] or after[k]["unverified"]]
    now = datetime.now(timezone.utc)
    start = datetime.fromisoformat(baseline["started_at"])
    rates, provider = _rates(data)
    start_items = [i for panel in before.values() for i in panel["items"]]
    end_items = [i for panel in after.values() for i in panel["items"]]
    opening = [i for i in start_items if _counted(i, rates)]
    closing = [i for i in end_items if _counted(i, rates)]
    # Splitting or consolidating the same holdings during a deposit earns nothing.
    # Use the closing layout for both sides if the total quantity didn't change.
    start_qty, end_qty = _quantities(start_items), _quantities(end_items)
    stable = {k for k in rates.minimums if start_qty[k] == end_qty[k] and start_qty[k]}
    if stable:
        opening = [i for i in opening if i["id"] not in stable]
        opening.extend(i for i in closing if i["id"] in stable)
    # Freeze one rate per item for both sides, even if an override changed
    # during the session. Values in an archived session never float.
    prices = _item_prices(opening + closing, rates)
    result = preview(dict(strategy=baseline["name"], source="wealth", price_source=provider,
                          before=opening, after=closing, prices=prices, cost_div=0, maps=1,
                          minutes=max(0.01, (now-start).total_seconds() / 60),
                          unresolved_before=sum(p["unresolved"] for p in before.values()),
                          unresolved_after=sum(p["unresolved"] for p in after.values())))
    fields = ("source", "price_source", "minutes", "items", "change_div", "change_unpriced",
              "before_div", "after_div", "before_unpriced", "after_unpriced",
              "unresolved_before", "unresolved_after")
    record = {key: result[key] for key in fields}
    record.update(id=baseline["id"], name=baseline["name"], started_at=baseline["started_at"],
                  saved_at=now.isoformat(), stale=stale, new_tabs=new, unverified=unverified,
                  change_partial=bool(result["change_partial"] or stale or unverified or new),
                  tabs=tab_names(data), before=before, after=after)
    return record


def _slot(item):
    row, col = item.get("row"), item.get("col")
    if type(row) is int and 0 <= row < 5 and type(col) is int and 0 <= col < 12:
        return row, col
    return None


def _inventory_additions(current, previous):
    """Match individual stacks before merging item types for pricing."""
    earlier = {_slot(i): i for i in previous if _confirmed(i) and _slot(i) is not None}
    additions, carried = [], []
    for item in current:
        if not _confirmed(item):
            continue
        old = earlier.pop(_slot(item), None)
        quantity = item["quantity"]
        if old and item["id"] == old["id"]:
            kept = min(quantity, old["quantity"])
            carried.append(dict(id=item["id"], name=item["name"], quantity=kept,
                                row=item["row"], col=item["col"]))
            quantity -= kept
        if quantity:
            additions.append(dict(id=item["id"], name=item["name"], quantity=quantity))
    return additions, carried


def _quantities(items):
    totals = Counter()
    for item in items:
        if _confirmed(item):
            totals[item["id"]] += item["quantity"]
    return totals


def _scan_rows(scans, rates, *, archive=False):
    """Only price units added since the preceding inventory scan."""
    recent = [s for s in scans if s.get("inventory")]
    if not archive:
        recent = recent[-100:]
    previous = recent[0].get("previous_slots") if recent else None
    rows = []
    for scan in recent:
        panel = scan["inventory"]
        inventory = _reading(scan, panel)
        stacks, carried = _inventory_additions(panel["items"], previous or [])
        # Test each new stack separately before grouping identical item IDs.
        # The next scan still compares against the unfiltered slot contents.
        stacks = [i for i in stacks if _counted(i, rates)]
        prices = _item_prices(stacks, rates)
        # Reuse the ledger's stack aggregation, price validation and decimal math.
        result = preview(dict(strategy="Scan", source="inventory", before=[], after=stacks,
                              prices=prices, cost_div=0, maps=1, minutes=1))
        items = [dict(id=i["id"], name=i["name"], quantity=i["after"],
                      price=i["price"], value=i["value"]) for i in result["items"]]
        items.sort(key=lambda i: (i["value"] is None, -(i["value"] or 0), i["name"]))
        unpriced = result["after_unpriced"]
        unresolved = inventory["unresolved"]
        unavailable = (unpriced or (unresolved and not carried)) and len(items) == unpriced
        method = scan.get("method", "Import")
        rows.append(dict(id=scan["id"], when=scan["when"], method=method,
                         map_loot=bool(items) and method != "After dump",
                         inventory_div=None if unavailable else result["after_div"], items=items,
                         carried=carried, initial=previous is None,
                         changed=previous is not None and _quantities(panel["items"]) != _quantities(previous),
                         partial=bool(unresolved or unpriced or inventory["unverified"]),
                         unresolved=unresolved, unpriced=unpriced, unverified=inventory["unverified"]))
        previous = panel["items"]
    return rows[::-1]


class WealthSessions:
    """Keep the starting readings across restarts and scan-log rotation."""

    def __init__(self, data):
        self.data = data
        self.archive = LocalData(data.folder / "sessions")

    def _history(self):
        rows = []
        for path in self.archive.folder.glob("*.json"):
            try:
                record = self.archive.read(path.stem, {})
                if (isinstance(record, dict) and record.get("source") == "wealth"
                        and record.get("id") == path.stem and str(UUID(path.stem)) == path.stem
                        and "started_at" in record and "saved_at" in record):
                    rows.append(record)
            except (OSError, ValueError, RecursionError):
                continue
        return sorted(rows, key=lambda r: r["saved_at"], reverse=True)

    def _baseline(self):
        baseline = self.data.read("active_session", None)
        if not baseline:
            return None
        key = str(UUID(baseline["id"]))
        # A previous save may have committed just before an interrupted shutdown.
        return None if (self.archive.folder / (key + ".json")).is_file() else baseline

    def state(self):
        with self.data.lock:
            scans = self.data.read("scans", [])
            panels = _panels(scans)
            baseline = self._baseline()
            active = _comparison(self.data, baseline, panels) if baseline else None
            rates, _ = _rates(self.data)
            return dict(available=list(panels), active=active, sessions=self._history(),
                        scans=_scan_rows(scans, rates))

    def action(self, payload):
        if not isinstance(payload, dict):
            raise ValueError("Invalid session request.")
        with self.data.lock:
            action = payload.get("action")
            baseline = self._baseline()
            if action == "start":
                if baseline:
                    raise ValueError("A wealth session is already running.")
                panels = _panels(self.data.read("scans", []))
                if not panels:
                    raise ValueError("Scan your inventory and stash tabs first.")
                name = payload.get("name", "")
                if not isinstance(name, str) or len(name) > 100:
                    raise ValueError("Use up to 100 characters for the session name.")
                baseline = dict(id=str(uuid4()), name=name.strip() or "Wealth session",
                                started_at=datetime.now(timezone.utc).isoformat(), panels=panels)
                self.data.put("active_session", baseline)
            elif action in ("finish", "cancel"):
                if not baseline or payload.get("id") != baseline["id"]:
                    raise ValueError("This session is no longer active. Refresh the page.")
                if action == "finish":
                    panels = _panels(self.data.read("scans", []))
                    record = _comparison(self.data, baseline, panels)
                    if len(record["stale"]) == len(record["before"]):
                        if payload.get("allow_no_scan") is not True:
                            raise ValueError("Take a new scan or confirm saving without a closing scan.")
                        # No closing observation is different from measuring zero gain.
                        # Keep the opening snapshot, its total and the elapsed time.
                        record.update(after={}, items=[], after_div=None, change_div=None,
                                      after_unpriced=None, change_unpriced=None, unresolved_after=None)
                    elif record["stale"] and payload.get("allow_partial") is not True:
                        raise ValueError("Refresh the remaining tabs or confirm an incomplete comparison.")
                    self.archive.put(str(UUID(record["id"])), record)
                self.data.put("active_session", None)
            else:
                raise ValueError("Unknown session action.")
            return self.state()
