"""Offline session calculations and an append-only UTF-8 JSON Lines ledger."""

from __future__ import annotations

import json
import logging
import math
import os
import threading
from contextlib import suppress
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4


# Also covers multiple Ledger instances used by concurrent HTTP requests.
_FILE_LOCK = threading.Lock()
_MAX_INTEGER = 2**53 - 1  # Largest exact integer in the browser's JSON reader.
_SOURCES = ("inventory", "currency", "normal", "quad", "ritual", "runes", "essence", "delirium", "wealth")


def _text(value, label: str, *, optional=False) -> str:
    if not isinstance(value, str) or (not optional and not value.strip()):
        raise ValueError(f"{label} must be text" if optional else f"Enter {label}.")
    value.encode("utf-8")  # Reject unpaired surrogates before writing anything.
    return value.strip()


def _count(value, label: str, minimum: int = 0) -> int:
    if type(value) is not int or not minimum <= value <= _MAX_INTEGER:
        raise ValueError(f"{label} must be a whole number of at least {minimum}.")
    return value


def _amount(value, label: str) -> float:
    if type(value) not in (int, float) or value < 0:
        raise ValueError(f"{label} must be a non-negative number.")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} is too large.") from error
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite.")
    return result


def _result(value: Decimal) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("The calculated amount is too large.")
    return result


def _snapshot(rows, label: str, names: dict) -> tuple[list, dict]:
    if not isinstance(rows, list):
        raise ValueError(f"{label} must be a list of confirmed items.")
    snapshot, totals = [], {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"Invalid item in {label}.")
        key = _text(row.get("id"), "an item ID")
        name = _text(row.get("name"), "an item name")
        if names.setdefault(key, name) != name:
            raise ValueError(f"Conflicting item names for {key}.")
        quantity = _count(row.get("quantity"), f"{name} quantity")
        totals[key] = _count(totals.get(key, 0) + quantity, f"Total of {name}")
        snapshot.append({"id": key, "name": name, "quantity": quantity})
    return snapshot, totals


def preview(payload: dict) -> dict:
    """Validate and calculate a session without touching the file system."""
    if not isinstance(payload, dict):
        raise ValueError("Expected a session record.")
    strategy = _text(payload.get("strategy"), "a strategy")
    note = _text(payload.get("note", ""), "Note", optional=True)
    price_source = _text(payload.get("price_source", "Manual"), "a price source")
    source = _text(payload.get("source", "inventory"), "a source")
    if source not in _SOURCES:
        raise ValueError(f"Unknown source. Choose one of {', '.join(_SOURCES)}.")
    raw_exclusions = payload.get("excluded", [])
    if not isinstance(raw_exclusions, list):
        raise ValueError("Expected a list of excluded item IDs.")
    excluded = dict.fromkeys(_text(k, "an excluded item ID") for k in raw_exclusions)
    # Keep incomplete comparisons distinguishable from measured zero-value runs.
    unresolved_before = _count(payload.get("unresolved_before", 0), "Unresolved before")
    unresolved_after = _count(payload.get("unresolved_after", 0), "Unresolved after")
    minutes = _amount(payload.get("minutes"), "Minutes")
    if minutes == 0:
        raise ValueError("Minutes must be greater than zero.")
    maps = _count(payload.get("maps"), "Maps", 1)
    cost = _amount(payload.get("cost_div"), "Costs")
    if not isinstance(payload.get("prices"), dict):
        raise ValueError("Expected unit prices by item ID.")
    prices = {}
    for raw_id, value in payload["prices"].items():
        key = _text(raw_id, "a price item ID")
        if key in prices:
            raise ValueError(f"Duplicate prices for {key}.")
        prices[key] = _amount(value, f"Price for {key}")

    names = {}
    before, start = _snapshot(payload.get("before"), "Before", names)
    after, end = _snapshot(payload.get("after"), "After", names)
    before_div = after_div = change = gross = Decimal(0)
    before_unpriced = after_unpriced = change_unpriced = unpriced = 0
    items = []
    for key, name in names.items():
        if name == "Divine Orb":
            prices.setdefault(key, 1.0)
        price = prices.get(key)
        initial, final = start.get(key, 0), end.get(key, 0)
        delta = final - initial
        rate = Decimal(str(price)) if price is not None else None
        value = rate * delta if rate is not None else None
        # Holdings include decreases. Farming revenue still counts gains only.
        if key not in excluded:
            if rate is None:
                before_unpriced += int(initial > 0)
                after_unpriced += int(final > 0)
                change_unpriced += int(delta != 0)
                unpriced += int(delta > 0)
            else:
                before_div += rate * initial
                after_div += rate * final
                change += value
                if delta > 0:
                    gross += value
        items.append({
            "id": key, "name": name, "before": initial,
            "after": final, "delta": delta, "price": price,
            "value": _result(value) if value is not None else None, "excluded": key in excluded,
        })
    net = gross - Decimal(str(cost))
    return {
        "strategy": strategy, "minutes": minutes, "maps": maps, "price_source": price_source,
        "cost_div": cost, "prices": prices, "before": before, "after": after,
        "note": note, "items": items, "gross_div": _result(gross),
        "net_div": _result(net), "div_per_hour": _result(net * 60 / Decimal(str(minutes))),
        "unpriced": unpriced, "excluded": list(excluded), "source": source,
        "unresolved_before": unresolved_before, "unresolved_after": unresolved_after,
        "partial": bool(unpriced or unresolved_before or unresolved_after),
        "before_div": _result(before_div), "after_div": _result(after_div),
        "before_unpriced": before_unpriced, "after_unpriced": after_unpriced,
        "change_div": _result(change), "change_unpriced": change_unpriced,
        "change_partial": bool(change_unpriced or unresolved_before or unresolved_after),
    }


class Ledger:
    """Append to the authoritative ledger and mirror each new session for browsing."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def save(self, payload: dict) -> dict:
        record = preview(payload)
        with _FILE_LOCK:
            record["id"] = str(uuid4())
            record["saved_at"] = datetime.now(timezone.utc).isoformat()
            line = json.dumps(record, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a+b") as stream:
                # Preserve even a torn final entry. Never concatenate a new entry onto it.
                stream.seek(0, os.SEEK_END)
                if stream.tell():
                    stream.seek(-1, os.SEEK_END)
                    if stream.read(1) != b"\n":
                        line = b"\n" + line
                stream.write(line + b"\n")
                stream.flush()
                os.fsync(stream.fileno())
        # The append has committed. A failed convenience copy must never make
        # the caller retry an already saved farming session.
        try:
            self._mirror(record)
        except OSError:
            logging.getLogger(__name__).warning("Saved %s in the ledger only.", record["id"])
        return record

    def _mirror(self, record: dict) -> None:
        folder = self.path.parent / "sessions"
        folder.mkdir(exist_ok=True)
        target = folder / (record["id"] + ".json")
        temp = target.with_suffix(".tmp")
        stream = temp.open("x", encoding="utf-8", newline="\n")
        try:
            with stream:
                json.dump(record, stream, indent=2, ensure_ascii=False, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, target)
        except OSError:
            with suppress(OSError):
                temp.unlink()
            raise

    def list(self) -> list[dict]:
        sessions = []
        with _FILE_LOCK:
            try:
                stream = self.path.open("rb")
            except FileNotFoundError:
                return []
            with stream:
                for line in stream:
                    try:
                        record = json.loads(line.decode("utf-8-sig"))
                        if not isinstance(record, dict):
                            continue
                        UUID(_text(record.get("id"), "session ID"))
                        datetime.fromisoformat(_text(record.get("saved_at"), "timestamp"))
                        # Reproduce calculations from the captured prices only. Do not
                        # consult the latest price feed or trust extra fields in the log.
                        session = preview(record)
                        session.update(id=record["id"], saved_at=record["saved_at"])
                    except (ValueError, RecursionError):
                        continue
                    sessions.append(session)
        sessions.reverse()
        return sessions
