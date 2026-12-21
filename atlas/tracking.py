"""Reconcile automatic inventory readings with local map instances."""
from bisect import bisect_right
from datetime import datetime, timezone
from threading import Event, Thread

from .wealth import _confirmed, _inventory_additions, _quantities


_FIRST_OPEN_SECONDS = 600
_REPEAT_SECONDS = 180


def stamp(iso):
    return datetime.fromisoformat(iso).timestamp()


def current_time():
    return datetime.now(timezone.utc)


def clean_settings(payload, catalog):
    if not isinstance(payload, dict):
        raise ValueError("Invalid tracking settings.")
    idle, exclusions = payload.get("idle_minutes"), payload.get("exclude")
    if type(idle) is not int or not 1 <= idle <= 180:
        raise ValueError("Choose 1 to 180 minutes of inactivity.")
    if not isinstance(exclusions, list) or any(
            not isinstance(k, str) or k not in catalog for k in exclusions):
        raise ValueError("Select items from the catalogue.")
    return dict(idle_minutes=idle, exclude=sorted(set(exclusions)))


def _linker(maps):
    # Leaving the hideout or entering another map ends a visit immediately.
    events = []
    for run in maps:
        events.extend((stamp(s["start"]), 1, None) for s in run["segments"])
        events.extend((stamp(t), 1, None) for t in run.get("return_ends", []))
        events.extend((stamp(t), 0, run) for t in run["returns"])
    events.sort(key=lambda e: e[:2])
    times = [e[0] for e in events]

    def match(when):
        pos = bisect_right(times, when) - 1
        if pos >= 0 and when - times[pos] <= _FIRST_OPEN_SECONDS:
            return events[pos][2], times[pos]
        return None, None
    return match


def _combine(target, row, prior):
    # A fresh visit to the same map after a deposit can bring more loot.
    # Within one visit only count the highest observed gain of each item.
    items = {i["id"]: i for i in target["items"]}
    for item in row["items"]:
        key = item["id"]
        if key in items:
            old, new = items[key]["quantity"], item["quantity"]
            items[key]["quantity"] = max(old, prior.get(key, 0) + new)
        else:
            items[key] = dict(item)
    target.update(items=list(items.values()), changed=target["changed"] or row["changed"],
                  map_loot=target["map_loot"] or row["map_loot"], when=row["when"],
                  unresolved=max(row["unresolved"], target["unresolved"]),
                  unverified=target["unverified"] or row["unverified"])
    target["readings"].append(row["id"])
    row.update(items=[], map_loot=False, changed=False, duplicate_of=target["id"])


def group(rows, scans, settings, maps, available, minimums=None):
    """Preserve raw IDs and post-dump baselines. Only the leading row earns loot."""
    excluded = set(settings["exclude"])
    match = _linker(maps)
    previous = None
    anchor, by_map, visits = None, {}, {}
    dumped = set()
    for scan in scans:
        row = rows.get(scan["id"])
        if not row:
            continue
        slots = scan["inventory"]["items"]
        before = previous if previous is not None else scan.get("previous_slots", [])
        previous = slots
        row["carried"] = [s for s in row["carried"] if s["id"] not in excluded]
        row["carried"].extend(dict(id=i["id"], name=i["name"], quantity=i["quantity"],
                                  row=i.get("row"), col=i.get("col"), permanent=True)
                              for i in slots if _confirmed(i) and i["id"] in excluded)
        row["items"] = [s for s in row["items"] if s["id"] not in excluded]
        row["map_loot"] = bool(row["items"])
        row["readings"] = [row["id"]]
        if row["method"] not in ("Stash open", "Auto", "F8"):
            if anchor and row["method"] == "After dump" and anchor["key"]:
                dumped.add((anchor["key"], anchor["visit"]))
            anchor = None
            continue
        when = stamp(row["when"])
        run, visit = match(when)
        key = run["id"] if run else None
        # Allow a slow first stash opening. Do not extend the usual window
        # for repeated openings or turn later withdrawals into map loot.
        late_repeat = (key, visit) in visits and when - visit > _REPEAT_SECONDS
        if (key, visit) in dumped or late_repeat or (available and not run):
            # Keep transfers and late hideout visits in All inventory scans.
            reason = ("after_dump" if (key, visit) in dumped else
                      "late_repeat" if late_repeat else "no_return")
            row.update(map_loot=False, unlinked=True, link_reason=reason)
            anchor = None
            continue
        if run and key not in by_map:
            row.update(map_name=run["name"], map_ids=[key], start=run["start"],
                       seconds=run["seconds"], map_end=run["end"], map_loot=True)
            by_map[key] = row
        # The post-dump reading resets the baseline. Unlinked repeated
        # openings belong together only while the same visit is recent.
        types = set(_quantities(slots)) - excluded
        # Without a log, distinguish genuinely different loot from a quick
        # repeat even when there was no intervening closing inventory.
        similar = (anchor and 2*len(types & anchor["types"]) >= max(len(types), len(anchor["types"])))
        if (anchor and anchor["key"] == key and anchor["visit"] == visit
                and (key or (similar and 0 <= when - anchor["last"] <= 30))):
            anchor["last"] = when
            before_totals = anchor["before"]
            now = _quantities(slots)
            names = {i["id"]: i["name"] for i in slots if _confirmed(i)}
            gains = now - before_totals
            if minimums:
                # Repeated openings use the initial visit baseline. Two distinct
                # sub-threshold gains must never combine into one qualifying drop.
                additions, _ = _inventory_additions(slots, anchor["slots"])
                eligible = _quantities(i for i in additions if i["quantity"] >= minimums.get(i["id"], 1))
                for k in gains.keys() & minimums.keys():
                    n = min(gains[k], eligible[k])
                    gains[k] = n if n >= minimums[k] else 0
            row["items"] = [dict(id=k, name=names[k], quantity=n)
                            for k, n in gains.items() if n and k not in excluded]
            row["map_loot"] = bool(row["items"])
            _combine(anchor["row"], row, anchor["prior"])
            continue
        prior = {}
        if run and by_map[key] is not row:
            target = by_map[key]
            prior = visits.setdefault((key, visit), _quantities(target["items"]))
            _combine(target, row, prior)
        else:
            target = row
            if run:
                visits[key, visit] = prior
        anchor = dict(row=target, key=key, last=when, before=_quantities(before), visit=visit,
                      prior=prior, types=types, slots=before)
    for row in rows.values():
        if (not available and row["map_loot"] and row["method"] in ("Stash open", "Auto")
                and not row.get("map_ids")):
            row.update(estimated=True, map_ids=["estimate-" + row["id"]])
    return rows


def _elapsed(run, idle):
    seconds = run["seconds"]
    now = current_time().timestamp()
    for segment in run["segments"]:
        start = stamp(segment["start"])
        end = stamp(segment["end"]) if segment["end"] else now
        for a, b in idle:
            seconds -= max(0, min(end, b) - max(start, a))
    return max(0, round(seconds))


class Tracking:
    def __init__(self, data, catalog, log=None, idle=None, *, library=None, learning=None):
        self.data, self.catalog, self.log, self.idle = data, catalog, log, idle
        self.library = library if library is not None else data
        self.learning = learning
        self.stop = Event()
        self.thread = None
        self.since = current_time().isoformat()
        self.maps = {}
        self.available = False
        self.breaks = []

    def start(self):
        if self.log and not self.thread:
            self.thread = Thread(target=self._background, daemon=True)
            self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)

    def _background(self):
        while not self.stop.is_set():
            try:
                self.refresh()
            except (OSError, ValueError):
                self.available = False
            self.stop.wait(12)

    def settings(self):
        supplies = [k for k in ("wisdom", "omen-of-amelioration") if k in self.catalog]
        return self.data.read("tracking", dict(idle_minutes=10, exclude=supplies))

    def configure(self, payload):
        with self.data.lock:
            updated = clean_settings(payload, {**self.catalog, **self.extra_names()})
            self.data.put("tracking", updated)
            return self.options()

    def extra_names(self):
        extras = {e["item_id"]: e["name"] for e in self.library.read("learning", [])
                  if e["item_id"].startswith("manual-")}
        if self.learning:
            for entry in self.learning.included():
                if entry["item_id"].startswith("manual-"):
                    extras.setdefault(entry["item_id"], entry["name"])
        for key in self.settings()["exclude"]:
            if key.startswith("manual-"):
                extras.setdefault(key, key[7:])
        return extras

    def options(self):
        settings = self.settings()
        return dict(idle_minutes=settings["idle_minutes"], custom=self.extra_names(),
                    exclude=settings["exclude"], log=self.available)

    def refresh(self):
        if not self.log:
            return
        with self.data.lock:
            status = self.log.state()
            archive = self.data.read("map_history", {})
            if "since" not in archive:
                first = next((s["when"] for s in self.data.read("scans", []) if s.get("inventory")
                              and s.get("method") in ("Stash open", "Auto", "F8")), self.since)
                self.since = first
            else:
                self.since = archive["since"]
            self.available = status["available"]
            earliest = stamp(self.since)
            runs = dict(archive.get("maps", {}))
            for key, run in list(runs.items()):
                if not run["end"]:
                    runs[key] = dict(run, end=run["segments"][-1]["start"])
            if self.available:
                # At startup only the return still open at the first reading
                # can use the longer grace period. Do not import older maps
                # which had already been superseded before tracking began.
                prior, _ = _linker(status["maps"])(earliest)
                for run in status["maps"]:
                    if (run is not prior and stamp(run["start"]) < earliest
                            and stamp(run["end"] or self.since) < earliest - _REPEAT_SECONDS):
                        continue
                    runs[run["id"]] = run
            # Open run seconds are calculated live. Write only on area changes.
            keep = {k: (v if v["end"] else dict(v, seconds=0)) for k, v in runs.items()}
            if archive.get("maps") != keep:
                self.data.put("map_history", dict(since=self.since, maps=keep))
            if self.idle:
                active = self.available and any(not r["end"] for r in runs.values())
                periods = self.idle.update(current_time(), self.settings()["idle_minutes"] if active else 0)
                self.breaks = [(stamp(a), stamp(b)) for a, b in periods]
            self.maps = {k: dict(v, seconds=_elapsed(v, self.breaks)) for k, v in runs.items()}

    def inventories(self, scans):
        old = self.data.read("inventory_history", {})
        fresh = [s for s in scans if s.get("inventory")][-100:]
        live = {s["id"] for s in fresh}
        return [s for key, s in old.items() if key not in live] + fresh

    def group(self, rows, scans, minimums=None):
        self.refresh()
        return group(rows, scans, self.settings(), list(self.maps.values()), self.available, minimums)

    def activity(self, shots):
        with self.data.lock:
            rates, _, rows = shots._read()
            snapshots = shots._list(rows, rates)["snapshots"]
            settings = self.settings()
            return self._activity(snapshots, settings)

    def _activity(self, snapshots, settings):
        idle = settings["idle_minutes"] * 60
        now = current_time().timestamp()
        runs, drops, linked = [], [], set()
        for row in snapshots:
            if not row["map_loot"] or not row.get("map_ids"):
                continue
            name = row["name"] or row.get("map_name") or "Inventory"
            for item in row["items"]:
                if item["quantity"] > 0 and (item["value"] or 0) > 0:
                    drops.append(dict(id=row["id"], name=item["name"], item_id=item["id"],
                                      quantity=item["quantity"], price=item["price"], value=item["value"],
                                      when=row["when"], source=name))
            keys = row.get("map_ids", [])
            linked.update(keys)
            maps = [self.maps[k] for k in keys if k in self.maps]
            start = min((m["start"] for m in maps), default=row["when"])
            end = max((m["end"] or current_time().isoformat() for m in maps), default=row["when"])
            seconds = sum(m["seconds"] for m in maps)
            if not maps and row["start"]:
                gap = stamp(end) - stamp(row["start"])
                if 0 < gap <= idle:
                    start, seconds = row["start"], round(gap)
            runs.append(dict(id=row["id"], name=name, start=start, when=end,
                             seconds=seconds, count=len(keys), partial=row["partial"] or not maps,
                             revenue_div=row["revenue_div"], cost_div=row["cost_div"],
                             inventory_div=row["inventory_div"]))
        for key, run in self.maps.items():
            if key in linked:
                continue
            runs.append(dict(id=None, name=run["name"], start=run["start"], when=run["end"],
                             seconds=run["seconds"], count=1, partial=True,
                             revenue_div=0, cost_div=0, inventory_div=None))
        sessions = []
        for run in sorted(runs, key=lambda x:x["start"]):
            if not sessions or stamp(run["start"]) - stamp(sessions[-1]["end"] or run["start"]) >= idle:
                sessions.append(dict(id=run["start"], name="Mapping", start=run["start"],
                                     status="Finished", seconds=0, maps=0, runs=[],
                                     revenue_div=0, cost_div=0, net_div=0, partial=False))
            session = sessions[-1]
            session["runs"].append(run)
            session["end"] = run["when"]
            session["maps"] += run["count"]
            session["seconds"] += run["seconds"]
            session["partial"] |= run["partial"]
            session["revenue_div"] += run["revenue_div"]
            session["cost_div"] += run["cost_div"]
            session["net_div"] = session["revenue_div"] - session["cost_div"]
        if sessions:
            last = sessions[-1]
            paused = ((last["end"] and now-stamp(last["end"]) >= idle)
                      or (self.breaks and self.breaks[-1][1] >= now-2))
            last["status"] = "Paused" if paused else "Active"
        for session in sessions:
            session["runs"].reverse()
        return dict(enabled=True, log=self.available,
                    idle_minutes=settings["idle_minutes"], sessions=sessions[::-1],
                    drops=sorted(drops, key=lambda x:-x["value"]))
