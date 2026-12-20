"""Editable inventory snapshots, independent of the raw slot comparisons."""
from decimal import Decimal

from .wealth import _counted, _item_prices, _rates, _scan_rows


_MAX_QUANTITY = 2**53 - 1
_MAX_ITEMS = 1000


def _label(text, limit, *, required=True):
    if (not isinstance(text, str) or len(text) > limit or not text.isprintable()
            or (required and not text.strip())):
        raise ValueError(f"Use up to {limit} printable characters for the name or item ID.")
    return text.strip()


def _edit_items(items, rates):
    if not isinstance(items, list) or len(items) > _MAX_ITEMS:
        raise ValueError(f"Submit a list of up to {_MAX_ITEMS} snapshot items.")
    clean = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid snapshot item.")
        key, name = _label(item.get("id"), 200), _label(item.get("name"), 200)
        qty, price = item.get("quantity"), item.get("price")
        if type(qty) is not int or not 1 <= abs(qty) <= _MAX_QUANTITY:
            raise ValueError("Use a nonzero whole quantity. Use a negative quantity for a cost.")
        if price is not None and (type(price) not in (int, float) or not 0 <= price <= 1e12):
            raise ValueError("Enter a nonnegative unit price in Divines or leave it blank.")
        row = dict(id=key, name=name, quantity=qty)
        # An absent price follows the current ledger rate. An explicit null
        # can intentionally leave a normally priced item out of this estimate.
        if "price" in item and price != _item_prices([row], rates).get(key):
            row["price"] = price
        clean.append(row)
    return clean


def _valued(row, rates, previous_id):
    items = []
    revenue = cost = Decimal(0)
    unpriced = 0
    prices = _item_prices(row["items"], rates)
    for item in row["items"]:
        # Repeated visits can reconstruct additions. Retain explicit corrections.
        if not row["edited"] and not _counted(item, rates):
            continue
        price = item.get("price", prices.get(item["id"]))
        value = None
        if price is None:
            unpriced += 1
        else:
            amount = Decimal(str(price)) * item["quantity"]
            if amount >= 0:
                revenue += amount
            else:
                cost -= amount
            value = float(amount)
        items.append(dict(item, price=price, value=value))
    unavailable = (unpriced or (row["unresolved"] and not row["carried"] and not row["edited"]
                                and row["method"] != "After dump")) and len(items) == unpriced
    return dict(row, items=items, previous_id=previous_id, unpriced=unpriced,
                partial=bool(unpriced or row["unresolved"] or row["unverified"]),
                revenue_div=float(revenue), cost_div=float(cost),
                inventory_div=None if unavailable else float(revenue - cost))


def _merge(older, newer):
    # Keep distinct manual prices and opposite signs separate. Otherwise
    # buying and finding the same item would obscure both cost and revenue.
    combined = {}
    for item in older["items"] + newer["items"]:
        group = (item["id"], item["name"], "price" in item, item.get("price"), item["quantity"] > 0)
        if group in combined:
            combined[group]["quantity"] += item["quantity"]
            if abs(combined[group]["quantity"]) > _MAX_QUANTITY:
                raise ValueError("The merged stack would be too large.")
        else:
            combined[group] = item.copy()
    if len(combined) > _MAX_ITEMS:
        raise ValueError("Too many different items to merge into one editable snapshot.")
    return dict(older, start=older["start"] or older["when"], when=newer["when"],
                items=list(combined.values()),
                map_ids=list(dict.fromkeys(older.get("map_ids", []) + newer.get("map_ids", []))),
                readings=older.get("readings", [older["id"]]) + newer.get("readings", [newer["id"]]),
                seconds=(older.get("seconds") or 0) + (newer.get("seconds") or 0) or None,
                map_end=newer.get("map_end"),
                merged=older["merged"] + newer["merged"], name=older["name"] or newer["name"],
                pinned=older["pinned"] or newer["pinned"], edited=True,
                carried=older["carried"] + newer["carried"],
                unresolved=older["unresolved"] + newer["unresolved"],
                unverified=older["unverified"] or newer["unverified"],
                changed=older["changed"] or newer["changed"])


def _inventory(scans, rates, *, archive=False):
    start = None
    rows = {}
    for row in reversed(_scan_rows(scans, rates, archive=archive)):
        # The closing reading establishes the next baseline. A deposit or
        # rearrangement cannot itself be a new source of loot.
        items = [] if row["method"] == "After dump" else [
            dict(id=i["id"], name=i["name"], quantity=i["quantity"]) for i in row["items"]
        ]
        # Derived prices and totals are calculated for the response only.
        rows[row["id"]] = dict(id=row["id"], method=row["method"], when=row["when"],
                               map_loot=row["map_loot"], changed=row["changed"], initial=row["initial"],
                               carried=row["carried"], unresolved=row["unresolved"],
                               unverified=row["unverified"], items=items, name="", pinned=False,
                               merged=1, edited=False, start=start)
        start = row["when"]
    return rows


class Snapshots:
    """Keep edits in one atomic file. Never delete or rewrite the scan ledger."""

    def __init__(self, data, tracking=None):
        self.data = data
        self.tracking = tracking
        self.data.retain_loot = bool(tracking)

    def _read(self):
        rates, _ = _rates(self.data)
        scans = self.data.read("scans", [])
        if self.tracking:
            scans = self.tracking.inventories(scans)
        raw = _inventory(scans, rates, archive=bool(self.tracking))
        if self.tracking:
            raw = self.tracking.group(raw, scans, rates.minimums)
        # A null record hides a deleted or absorbed scan. Once that scan
        # rotates out, its marker can be dropped on the next write.
        saved = {k: v for k, v in self.data.read("snapshots", {}).items()
                 if v is not None or k in raw}
        rows = raw.copy()
        for key, entry in saved.items():
            if entry is None:
                rows.pop(key, None)
            elif key in raw and not entry["edited"]:
                # Pins and names survive rotation without masking a subsequent
                # correction of an inventory scan that's still in the ledger.
                rows[key] = dict(raw[key], name=entry["name"], pinned=entry["pinned"],
                                 start=raw[key]["start"] or entry["start"])
            elif self.tracking and key in raw and raw[key].get("map_ids") and entry["merged"] == 1:
                # Edits freeze the items, not the estimated map identity. A
                # later log read can attach a real instance and its timing.
                rows[key] = dict(raw[key], name=entry["name"], pinned=entry["pinned"],
                                 items=entry["items"], edited=True, changed=True, map_loot=True)
            else:
                rows[key] = entry
        return rates, saved, rows

    def _list(self, rows, rates):
        snapshots, previous_id = [], None
        excluded = set(self.tracking.settings()["exclude"]) if self.tracking else set()
        for row in sorted(rows.values(), key=lambda r: r["when"]):
            if row["edited"] and excluded:
                row = dict(row, items=[i for i in row["items"] if i["quantity"] < 0 or i["id"] not in excluded])
            snapshots.append(_valued(row, rates, previous_id))
            if row["map_loot"]:
                previous_id = row["id"]
        return {"snapshots": snapshots[::-1]}

    def state(self):
        with self.data.lock:
            rates, _, rows = self._read()
            return self._list(rows, rates)

    def action(self, payload):
        if not isinstance(payload, dict) or not isinstance(payload.get("id"), str):
            raise ValueError("Select a snapshot.")
        key, action = payload["id"], payload.get("action")
        with self.data.lock:
            rates, saved, rows = self._read()
            if key not in rows:
                raise ValueError("This snapshot is no longer available. Refresh the list.")
            row = rows[key]
            if action == "pin":
                row["pinned"] = not row["pinned"]
            elif action == "rename":
                row["name"] = _label(payload.get("name"), 100, required=False)
            elif action == "set":
                row.update(items=_edit_items(payload.get("items"), rates), edited=True,
                           map_loot=True, changed=True)
            elif action == "merge":
                target = next(s["previous_id"] for s in self._list(rows, rates)["snapshots"]
                              if s["id"] == key)
                if target is None:
                    raise ValueError("There is no earlier loot snapshot to merge into.")
                if payload.get("previous_id", target) != target:
                    raise ValueError("The previous snapshot changed. Refresh the list and try again.")
                saved[target] = rows[target] = _merge(rows[target], row)
            elif action != "delete":
                raise ValueError("Unknown snapshot action.")
            if action in ("delete", "merge"):
                del rows[key]
                saved[key] = None
            else:
                saved[key] = row
            result = self._list(rows, rates)
            self.data.put("snapshots", saved)
            return result
